import argparse
import json
import os
import shutil
import stat
import subprocess
import time
from pathlib import Path

import psutil

parser = argparse.ArgumentParser()
parser.add_argument(
    "--maximum-backup-size-percent",
    type=int,
    dest="maximum_backup_size_percent",
    required=True,
    choices=range(100),
    help="The directory from which the data should be encrypted.",
)
parser.add_argument(
    "--maximum-percent-with-spared",
    type=int,
    dest="maximum_percent_with_spared",
    required=True,
    choices=range(100),
    help="How full the disk may be while spared versions do not count.",
)
parser.add_argument(
    "--backups-folder-path",
    type=str,
    dest="backup_dir",
    required=True,
    help="The folder in which the backups are stored",
)
args = parser.parse_args()

LARGEST_MANIFEST = 4 * 1024 * 1024
STAMP_FILE = "directory_stemp.json"
SPARED_WITHOUT_MARK = set()


def print_used_disc_space(backup_dir):
    print(
        f"{psutil.disk_usage(backup_dir).percent:.0f} % of disk {backup_dir} are used"
    )


def is_directory_used_by_another_process(directory_path):
    process = subprocess.run(["lsof", directory_path], capture_output=True, check=False)
    return process.returncode == 0


def failed_parts(version_path):
    """
    Args:
        version_path: the folder of one version of a backup.

    Returns:
        What its ``manifest.json`` names as ``failed``. None when it has no such
        file or field, or the file is a link, too large or no JSON.
    """
    manifest = Path(version_path) / "manifest.json"
    try:
        if not stat.S_ISREG(manifest.lstat().st_mode):
            return None
        with manifest.open(encoding="utf-8") as text:
            document = json.loads(text.read(LARGEST_MANIFEST))
    except (OSError, ValueError, RecursionError):
        return None
    return document.get("failed") if isinstance(document, dict) else None


def is_complete(version_path):
    """
    Args:
        version_path: the folder of one version of a backup.

    Returns:
        Whether its manifest says that nothing failed. Without that field the
        stamp of a whole backup decides.
    """
    failed = failed_parts(version_path)
    if failed is None:
        return (Path(version_path) / STAMP_FILE).is_file()
    return failed == {}


def newest_complete_version(versions, versions_directory):
    """
    Args:
        versions: the versions of one backup, the oldest first.
        versions_directory: the folder that holds them.

    Returns:
        The newest complete one, None when there is none.
    """
    return next(
        (
            version
            for version in reversed(versions)
            if is_complete(Path(versions_directory) / version)
        ),
        None,
    )


def deletion_order(versions, complete, versions_directory):
    """
    Args:
        versions: the versions of one backup, the oldest first.
        complete: the newest complete one, None when there is none.
        versions_directory: the folder that holds them.

    Returns:
        The versions in the order they may go. A complete one that cannot be
        spared comes right before the newest, so it stands in no other's way.
    """
    if (
        complete is None
        or failed_parts(Path(versions_directory) / complete) is not None
    ):
        return versions
    kept = {complete, *versions[-1:]}
    return sorted(versions, key=lambda version: (version in kept, version))


def spared_mark(version_path):
    """
    Args:
        version_path: the folder of one version of a backup.

    Returns:
        The file that says a run had to delete this version and spared it. It
        names the inode of the folder, so a copy of the folder does not carry it.
    """
    folder = Path(version_path)
    return folder / f".spared-{folder.stat().st_ino}"


def spare(version_path):
    """
    Args:
        version_path: the folder of a version that had to go and stays. It gets
            the mark. On a disk that refuses the mark only this run knows it.
    """
    try:
        spared_mark(version_path).hardlink_to(Path(version_path) / "manifest.json")
    except OSError as exc:
        print(f"Directory {version_path} is spared without a mark: {exc}")
        SPARED_WITHOUT_MARK.add(Path(version_path))


def spared_in(versions_directory):
    """
    Args:
        versions_directory: the folder that holds the versions of one backup.

    Returns:
        The paths of those that carry the mark, or that this run spared without
        one. The newest one is never among them, whoever marked it.
    """
    versions = sorted(os.listdir(versions_directory))
    paths = [Path(versions_directory) / version for version in versions[:-1]]
    return [
        path
        for path in paths
        if failed_parts(path) is not None
        and (path in SPARED_WITHOUT_MARK or os.path.lexists(spared_mark(path)))
    ]


def spared_versions(backup_dir):
    return [
        path
        for versions_directory in Path(backup_dir).glob("*/*")
        if versions_directory.is_dir()
        for path in spared_in(versions_directory)
    ]


def size_of(versions):
    """
    Args:
        versions: the folders of some versions.

    Returns:
        The bytes that the deletion of all of them frees. Files they share with
        another version do not count.
    """
    blocks = 0
    links_left = {}
    for version in versions:
        blocks += version.lstat().st_blocks
        for folder, inner, files in os.walk(version):
            for name in (*inner, *files):
                state = (Path(folder) / name).lstat()
                links = 1 if stat.S_ISDIR(state.st_mode) else state.st_nlink
                left = links_left.pop(state.st_ino, links) - 1
                if left:
                    links_left[state.st_ino] = left
                else:
                    blocks += state.st_blocks
    return 512 * blocks


def is_larger_than_maximum_backup_size(
    maximum_backup_size_percent, maximum_percent_with_spared, backup_dir
):
    """
    Args:
        maximum_backup_size_percent: how full the disk may be without the spared
            versions.
        maximum_percent_with_spared: how full it may be with them. The first
            limit counts instead when it is higher.
        backup_dir: the folder of all backups.

    Returns:
        Whether older versions have to go.
    """
    disk = psutil.disk_usage(backup_dir)
    if disk.percent > max(maximum_backup_size_percent, maximum_percent_with_spared):
        return True
    current_disc_usage_percent = disk.percent
    spared = size_of(spared_versions(backup_dir))
    if spared:
        current_disc_usage_percent = round(
            100 * (disk.used - spared) / (disk.used + disk.free), 1
        )
    return current_disc_usage_percent > maximum_backup_size_percent


def is_directory_deletable(version, versions, version_path, complete):
    print(f"Checking directory {version_path} ...")
    if version == versions[-1]:
        print(
            f"Directory {version_path} contains the last version of the backup. Skipped."
        )
        return False

    if version == complete:
        print(
            f"Directory {version_path} contains the last complete version of the backup. Skipped."
        )
        return False

    if is_directory_used_by_another_process(version_path):
        print(f"Directory {version_path} is used by another process. Skipped.")
        return False

    print(f"Directory {version_path} can be deleted.")
    return True


def delete_version(version_path, backup_dir):
    print(f"Deleting {version_path} to free space.")
    current_disc_usage_percent = psutil.disk_usage(backup_dir).percent
    shutil.rmtree(version_path)
    new_disc_usage_percent = psutil.disk_usage(backup_dir).percent
    difference_percent = current_disc_usage_percent - new_disc_usage_percent
    print(f"{difference_percent:6.2f} %% of drive freed")


def delete_spared_versions(backup_dir):
    for path in spared_versions(backup_dir):
        versions = sorted(os.listdir(path.parent))
        complete = newest_complete_version(versions, path.parent)
        if is_directory_deletable(path.name, versions, str(path), complete):
            delete_version(str(path), backup_dir)


def count_total_application_directories(backup_dir):
    total_app_directories = 0
    for host_backup_directory_name in os.listdir(backup_dir):
        host_backup_directory_path = str(Path(backup_dir) / host_backup_directory_name)
        total_app_directories += sum(
            Path(str(Path(host_backup_directory_path) / d)).is_dir()
            for d in os.listdir(host_backup_directory_path)
        )
    return total_app_directories


def count_total_version_folders(backup_dir):
    total_version_folders = 0
    for host_backup_directory_name in os.listdir(backup_dir):
        host_backup_directory_path = str(Path(backup_dir) / host_backup_directory_name)
        for application_directory in os.listdir(host_backup_directory_path):
            versions_directory = str(
                Path(host_backup_directory_path) / application_directory
            )
            total_version_folders += sum(
                Path(str(Path(versions_directory) / d)).is_dir()
                for d in os.listdir(versions_directory)
            ) - len(spared_in(versions_directory))
    return total_version_folders


def average_version_directories_per_application(backup_dir):
    total_app_directories = count_total_application_directories(backup_dir)
    total_version_folders = count_total_version_folders(backup_dir)

    if total_app_directories == 0:
        return 0

    average = total_version_folders / total_app_directories
    return int(average)


def get_amount_of_iteration(versions, average_version_directories_per_application):
    version_amount = len(versions)
    amount_of_iterations = (
        len(versions) + 1
    ) - average_version_directories_per_application
    print(f"Number of existing versions: {version_amount}")
    print(
        f"Number of average version directories per application: {average_version_directories_per_application}"
    )
    print(f"Amount of iterations: {amount_of_iterations}")
    return amount_of_iterations


def delete_iteration(backup_dir, average_version_directories_per_application):
    """Run one deletion pass over every application.

    Returns:
        The number of version directories deleted or spared during this pass.
    """
    deleted = 0
    for host_backup_directory_name in os.listdir(backup_dir):
        print(f"Iterating over host: {host_backup_directory_name}")
        host_backup_directory_path = str(Path(backup_dir) / host_backup_directory_name)
        for application_directory in os.listdir(host_backup_directory_path):
            print(f"Iterating over backup application: {application_directory}")
            versions_directory = (
                str(Path(host_backup_directory_path) / application_directory) + "/"
            )

            versions = os.listdir(versions_directory)
            versions.sort(reverse=False)
            complete = newest_complete_version(versions, versions_directory)
            spared = {path.name for path in spared_in(versions_directory)}
            versions = [version for version in versions if version not in spared]
            versions = deletion_order(versions, complete, versions_directory)
            version_iteration = 0
            while version_iteration < get_amount_of_iteration(
                versions, average_version_directories_per_application
            ):
                print_used_disc_space(backup_dir)
                version = versions[version_iteration]
                version_path = str(Path(versions_directory) / version)
                if is_directory_deletable(version, versions, version_path, complete):
                    delete_version(version_path, backup_dir)
                    deleted += 1
                elif version != versions[-1] and failed_parts(version_path) is not None:
                    spare(version_path)
                    deleted += 1
                version_iteration += 1
    return deleted


def check_time_left(start_time, time_limit):
    """
    Checks if there is time left within the given time limit.
    Prints the start time, the current time, and the remaining time.

    :param start_time: The start time of the process.
    :param time_limit: The total time limit for the process.
    :return: True if there is time left, False otherwise.
    """
    current_time = time.time()
    elapsed_time = current_time - start_time
    remaining_time = time_limit - elapsed_time

    start_time_str = time.strftime("%H:%M:%S", time.localtime(start_time))
    current_time_str = time.strftime("%H:%M:%S", time.localtime(current_time))
    remaining_time_str = time.strftime("%H:%M:%S", time.gmtime(remaining_time))
    is_time_left = remaining_time > 0

    print(f"Start time: {start_time_str}")
    print(f"Current time: {current_time_str}")
    if is_time_left:
        print(f"Remaining time: {remaining_time_str}")

    return remaining_time > 0


class TimeLimitExceededError(Exception):
    """Exception raised when the time limit for the process is exceeded."""

    def __init__(self, message="Time limit exceeded, terminating the process."):
        self.message = message
        super().__init__(self.message)


backup_dir = args.backup_dir
maximum_backup_size_percent = args.maximum_backup_size_percent
start_time = time.time()
time_limit = 3600
itteration_counter = 1
if psutil.disk_usage(backup_dir).percent > maximum_backup_size_percent:
    delete_spared_versions(backup_dir)
while is_larger_than_maximum_backup_size(
    maximum_backup_size_percent, args.maximum_percent_with_spared, backup_dir
):
    print(f"Delete Iteration: {itteration_counter}")
    if not check_time_left(start_time, time_limit):
        raise TimeLimitExceededError

    average_version_directories = average_version_directories_per_application(
        backup_dir
    )
    if average_version_directories <= 0:
        print(
            "No backup versions found to delete (average_version_directories=0). Exiting."
        )
        break
    print(
        f"Average version directories per application directory: {average_version_directories}"
    )
    if delete_iteration(backup_dir, average_version_directories) == 0:
        print(
            "No deletable backup version left; every remaining version is the last "
            "of its application. Exiting."
        )
        break
    itteration_counter += 1

print_used_disc_space(backup_dir)
if psutil.disk_usage(backup_dir).percent > maximum_backup_size_percent:
    for path in spared_versions(backup_dir):
        print(f"Directory {path} is still needed and keeps the disk above the limit.")
print("Cleaning up finished.")

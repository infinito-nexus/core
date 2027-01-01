import argparse
import os
import shutil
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
    "--backups-folder-path",
    type=str,
    dest="backup_dir",
    required=True,
    help="The folder in which the backups are stored",
)
parser.add_argument(
    "--finished-marks",
    nargs="+",
    dest="finished_marks",
    required=True,
    help="Names of the files of which a finished version holds one",
)
args = parser.parse_args()


def print_used_disc_space(backup_dir):
    print(
        f"{psutil.disk_usage(backup_dir).percent:.0f} % of disk {backup_dir} are used"
    )


def is_directory_used_by_another_process(directory_path):
    """
    Args:
        directory_path: the folder of a version.

    Returns:
        Whether a process holds a file open in it, at any depth. The exit code
        of lsof cannot tell: it is 1 as soon as one file of the tree is closed.
    """
    process = subprocess.run(
        ["lsof", "-t", "+D", directory_path], capture_output=True, check=False
    )
    return bool(process.stdout.strip())


def is_larger_than_maximum_backup_size(maximum_backup_size_percent, backup_dir):
    current_disc_usage_percent = psutil.disk_usage(backup_dir).percent
    return current_disc_usage_percent > maximum_backup_size_percent


def mark_paths(version_path):
    return [Path(version_path) / mark for mark in args.finished_marks]


def deletion_candidates(versions, versions_directory):
    """
    Args:
        versions: the versions of an application, oldest first.
        versions_directory: the folder that holds them.

    Returns:
        The versions without the last one, which may still be written, and
        without the newest one that carries a mark of a finished backup.
    """
    if not versions:
        return []
    kept = {versions[-1]: "the last version of the backup"}
    for version in reversed(versions):
        if any(mark.is_file() for mark in mark_paths(versions_directory + version)):
            kept.setdefault(version, "the newest finished version of the backup")
            break
    for version, reason in kept.items():
        print(f"Directory {versions_directory}{version} contains {reason}. Skipped.")
    return [version for version in versions if version not in kept]


def is_directory_deletable(version_path):
    print(f"Checking directory {version_path} ...")
    if is_directory_used_by_another_process(version_path):
        print(f"Directory {version_path} is used by another process. Skipped.")
        return False

    print(f"Directory {version_path} can be deleted.")
    return True


def delete_version(version_path, backup_dir):
    print(f"Deleting {version_path} to free space.")
    current_disc_usage_percent = psutil.disk_usage(backup_dir).percent
    for mark in mark_paths(version_path):
        mark.unlink(missing_ok=True)
    shutil.rmtree(version_path)
    new_disc_usage_percent = psutil.disk_usage(backup_dir).percent
    difference_percent = current_disc_usage_percent - new_disc_usage_percent
    print(f"{difference_percent:6.2f} %% of drive freed")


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
            )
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
        The number of version directories deleted during this pass.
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

            versions = sorted(os.listdir(versions_directory))
            amount = get_amount_of_iteration(
                versions, average_version_directories_per_application
            )
            for version in deletion_candidates(versions, versions_directory):
                if amount <= 0:
                    break
                print_used_disc_space(backup_dir)
                version_path = versions_directory + version
                if is_directory_deletable(version_path):
                    delete_version(version_path, backup_dir)
                    deleted += 1
                    amount -= 1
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
while is_larger_than_maximum_backup_size(maximum_backup_size_percent, backup_dir):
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
            "or the newest finished one of its application, or in use. Exiting."
        )
        break
    itteration_counter += 1

print_used_disc_space(backup_dir)
print("Cleaning up finished.")

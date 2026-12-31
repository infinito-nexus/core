# covers: utils/kubernetes/together.py utils/kubernetes/errors.py
import unittest

from utils.kubernetes.errors import RenderError
from utils.kubernetes.together import check_owner

CLAIM = "web-app-x-data"


def pod(user, *read_only, group=None):
    """
    Args:
        user: the user of its container.
        read_only: for each mount of the volume whether it only reads.
        group: the group the pod hands its volumes to.
    """
    mounts = [
        {"name": CLAIM, "mountPath": f"/{index}", "readOnly": reads}
        for index, reads in enumerate(read_only)
    ]
    return {
        "securityContext": {} if group is None else {"fsGroup": group},
        "containers": [
            {
                "securityContext": {"runAsUser": user},
                "volumeMounts": [{"name": "other", "readOnly": False}, *mounts],
            }
        ],
    }


class TestTheOwnerOfASharedVolume(unittest.TestCase):
    def check(self, **pods):
        check_owner("web-app-x", "data", CLAIM, pods)

    def test_one_user_may_write_from_several_services(self):
        self.check(web=pod(10, False, group=10), worker=pod(10, False, group=10))

    def test_another_user_may_read(self):
        self.check(web=pod(10, False, group=10), proxy=pod(30, True))
        self.check(proxy=pod(30, True), web=pod(10, False, group=10))

    def test_another_user_that_writes_is_refused(self):
        for mounts in ((False,), (True, False), (False, True)):
            with (
                self.subTest(mounts),
                self.assertRaisesRegex(
                    RenderError, "belongs to user 10 of 'web', and user 30 writes"
                ),
            ):
                self.check(web=pod(10, False), worker=pod(30, *mounts))

    def test_a_pod_that_hands_the_volume_to_another_group_is_refused(self):
        with self.assertRaisesRegex(RenderError, "to group 30, and 'web' needs it"):
            self.check(web=pod(10, False, group=10), proxy=pod(30, True, group=30))


if __name__ == "__main__":
    unittest.main()

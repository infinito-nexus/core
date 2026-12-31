import importlib.util
import unittest

from . import PROJECT_ROOT

PLUGIN = PROJECT_ROOT / "roles" / "web-app-atmo" / "filter_plugins" / "bridge_memory.py"
DORA = "did:plc:dora"
BERND = "did:plc:bernd"


def _filter():
    spec = importlib.util.spec_from_file_location("atmo_bridge_memory_plugin", PLUGIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.FilterModule().filters()["atmo_bridge_memory"]


def _event(did: str, record: str, number: str) -> dict:
    return {
        "kind": "event",
        "left": f"at://{did}/community.lexicon.calendar.event/{record}",
        "right": number,
        "known": {"cid": f"cid-{number}"},
    }


def _repository(did: str) -> dict:
    return {"kind": "repository", "left": did, "right": did, "known": {"rev": "r1"}}


def _state(at: float, *pairs: dict) -> dict:
    return {"at": at, "pairs": list(pairs), "values": []}


class TestBridgeMemory(unittest.TestCase):
    def setUp(self):
        self.join = _filter()

    def test_one_host_keeps_its_state_as_it_is(self):
        only = _state(10, _event(DORA, "a", "1"), _repository(DORA))
        self.assertEqual(self.join([None, only]), only)

    def test_without_a_state_there_is_no_memory(self):
        for states in ([], [None], [None, None]):
            with self.subTest(states=states):
                self.assertEqual(self.join(states), {})

    def test_an_event_only_an_older_host_knows_is_kept_and_compared_again(self):
        older = _state(10, _event(DORA, "gone", "1"), _repository(DORA))
        newer = _state(
            20, _event(BERND, "b", "2"), _repository(DORA), _repository(BERND)
        )
        self.assertEqual(
            self.join([older, newer]),
            _state(
                20,
                _event(BERND, "b", "2"),
                _event(DORA, "gone", "1"),
                _repository(BERND),
            ),
        )

    def test_the_host_that_ran_last_wins_for_the_same_record_and_the_same_number(self):
        newest = _state(30, _event(DORA, "a", "3"), _repository(DORA))
        older = _state(20, _event(DORA, "a", "1"))
        oldest = _state(10, _event(DORA, "other", "3"))
        self.assertEqual(self.join([oldest, newest, older]), newest)


if __name__ == "__main__":
    unittest.main()

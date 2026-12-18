import tempfile
from pathlib import Path

from tests.integration.meta.workflows import PROJECT_ROOT
from tests.integration.meta.workflows._fake_gh import logged_lines, run_with_fake_gh

CANCEL_DIR = PROJECT_ROOT / "scripts" / "github" / "cancel"
EMPTY_RUNS_JSON = '{"workflow_runs":[]}\n'
RUN_STATUSES = ("requested", "pending", "waiting", "queued", "in_progress")

CANCEL_GH_BODY = """\
shift

method="GET"
url=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --paginate)
            shift
            ;;
        -H)
            shift 2
            ;;
        -X)
            method="$2"
            shift 2
            ;;
        /repos/*)
            url="$1"
            shift
            ;;
        *)
            shift
            ;;
    esac
done

if [[ "${method}" == "POST" && "${url}" == */force-cancel ]]; then
    printf '%s\\n' "${url}" \\
        | sed -E 's#.*/actions/runs/([0-9]+)/force-cancel#\\1#' \\
        >> "${GH_FAKE_FORCE_LOG}"
    exit 0
fi

if [[ "${method}" == "POST" ]]; then
    run_id="$(printf '%s\\n' "${url}" | sed -E 's#.*/actions/runs/([0-9]+)/cancel#\\1#')"
    if [[ -n "${GH_FAKE_POST_ERROR:-}" ]]; then
        echo "${GH_FAKE_POST_ERROR}" >&2
        exit 1
    fi
    if [[ -n "${GH_FAKE_POST_ERROR_ONCE:-}" \\
          && ! -f "${GH_FAKE_CANCEL_LOG}.once" ]]; then
        touch "${GH_FAKE_CANCEL_LOG}.once"
        echo "${GH_FAKE_POST_ERROR_ONCE}" >&2
        exit 1
    fi
    printf '%s\\n' "${run_id}" >> "${GH_FAKE_CANCEL_LOG}"
    exit 0
fi

if [[ "${url}" == */actions/runs/[0-9]* ]]; then
    printf '%s\\n' "${GH_FAKE_RUN_STATUS:-completed}"
    exit 0
fi

if [[ "${url}" == */pulls* ]]; then
    cat "${GH_FAKE_RUNS_DIR}/pulls.json"
    exit 0
fi

status="$(printf '%s\\n' "${url}" | sed -nE 's#.*[?&]status=([^&]+).*#\\1#p')"
if [[ "${status}" == "${GH_FAKE_GET_ERROR_STATUS:-}" ]]; then
    echo "gh: simulated API failure for ${status}" >&2
    exit 1
fi
cat "${GH_FAKE_RUNS_DIR}/${status}.json"
"""


class CancelScriptMixin:
    def _run_cancel_script(
        self, script_path, env_overrides, runs_by_status, check=True
    ):
        """
        Args:
            script_path: The cancel script under test.
            env_overrides: Environment the script reads.
            runs_by_status: Listing JSON per run status, plus `pulls` for the
                open pull requests; a missing status lists no run.
            check: Raise when the script exits non-zero.

        Returns:
            The finished script and the run ids it cancelled; the run ids it
            force-cancelled land in `self.forced`.
        """
        with tempfile.TemporaryDirectory() as temp_dir_str:
            temp_dir = Path(temp_dir_str)
            runs_dir = temp_dir / "runs"
            runs_dir.mkdir()
            cancel_log = temp_dir / "cancel.log"
            force_log = temp_dir / "force.log"

            for status in RUN_STATUSES:
                (runs_dir / f"{status}.json").write_text(
                    runs_by_status.get(status, EMPTY_RUNS_JSON),
                    encoding="utf-8",
                )
            (runs_dir / "pulls.json").write_text(
                runs_by_status.get("pulls", "[]\n"), encoding="utf-8"
            )

            result = run_with_fake_gh(
                temp_dir,
                script_path,
                CANCEL_GH_BODY,
                {
                    "GH_FAKE_RUNS_DIR": str(runs_dir),
                    "GH_FAKE_CANCEL_LOG": str(cancel_log),
                    "GH_FAKE_FORCE_LOG": str(force_log),
                    **env_overrides,
                },
                check=check,
            )
            self.forced = logged_lines(force_log)
            return result, logged_lines(cancel_log)

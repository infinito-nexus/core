const SAFE_LINES_MAX = 40;
const BANNER = /^TASK \[(.+)\]/;
const SAFE_LINE =
  /^(?:(?:\S*\/)?(?:workspace|members|deploy|host|directory|lib|script)\.sh: |(?:bao\/)?preflight\.py: |(?:semaphore_members|members|user|organization)\.py: |\{"workspace":"[0-9a-f-]+","refused":"[a-z_]+"\}$)/;
const TOP_LEVEL_LINE = /^(?:fatal: (?!\[)|ERROR! |\[ERROR\]: (?!Task failed))/;

/**
 * Args:
 *   run: a finished task, its output as `lines`.
 *
 * Returns:
 *   The refusal and error lines of the scripts, Ansible's start-up errors and
 *   the banner of each failed Ansible step, never the result body of a step,
 *   which may carry credentials.
 */
function safeLines(run) {
  const picked = [];
  run.lines.forEach((line, index) => {
    const trimmed = line.trim();
    const bare = trimmed.replace(/^- /, "").replace(/^["']|["']$/g, "");
    if (SAFE_LINE.test(bare) || TOP_LEVEL_LINE.test(line)) {
      picked.push(bare);
      return;
    }
    if (/^(?:fatal|failed): \[/.test(trimmed)) {
      const banner = run.lines.slice(0, index).reverse().find((candidate) => BANNER.test(candidate.trim()));
      picked.push(`${banner ? banner.trim() : "TASK [unknown]"} ${trimmed.split("=>")[0].trim()}`);
    }
  });
  return picked.slice(-SAFE_LINES_MAX).join("\n") || "(none)";
}

module.exports = { BANNER, safeLines };

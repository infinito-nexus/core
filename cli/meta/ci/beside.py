from __future__ import annotations

from utils.symbol_glossary import keycap, to_emoji


def batches(
    rows: int, *, places: int, blocks: int, first: int, starred: int
) -> list[dict[str, str]]:
    """
    Args:
        rows: deploy rows of the whole sweep.
        places: deploy rows that hold a runner at once
            (``slots.parallel_rows``), times the waves of the queue window when
            rows may wait for one.
        blocks: chunk blocks the workflow declares (``slots.chunk_blocks``).
        first: lowest batch index the run deploys (``resume_from_chunk``).
        starred: leading batches that hold priority rows.

    Returns:
        One matrix row per batch from 1 on: its ``index``, the ``name`` of its
        job and the ``marker`` its discover job wears. A block the sweep
        leaves empty is named too, because the batch's own discovery decides
        what it deploys. Empty when *places* do not hold *rows* at once or the
        run resumes behind the last block.
    """
    if rows > places:
        return []
    markers = {
        index: f" {to_emoji('priority')}" if starred > index else ""
        for index in range(max(first, 1), blocks)
    }
    return [
        {
            "index": str(index),
            "name": f"{keycap(index)} Batch{marker}",
            "marker": marker,
        }
        for index, marker in markers.items()
    ]

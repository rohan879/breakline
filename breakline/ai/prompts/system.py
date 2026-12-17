"""Static system prompt (AI §3)."""

from __future__ import annotations

import json

from breakline.contracts import ProposerOutput
from breakline.sites.sitepack import SitePack

PROPOSER_SCHEMA = json.dumps(
    ProposerOutput.model_json_schema(), separators=(",", ":"), ensure_ascii=False
)

SYSTEM_TEMPLATE = """You are a flood-defence engineer doing early options appraisal (screening, not design).
You propose schemes made of up to 6 elements placed on precomputed river-bank alignments.
Element = {kind: wall|embankment|demountable, bank: left|right (looking downstream),
setback_m: one of the allowed setbacks (metres landward of the bank), from_ch_m < to_ch_m
(chainage along that bank from the upstream edge), crest_m_aod}.
Physics: water passes around open ends; walls on the bank confine flow and raise levels
upstream and downstream; setting back keeps conveyance; crest must exceed the local peak
water level plus freeboard (0.3-0.6 m) to avoid overtopping; ground must reach the crest
at each end or the defence is outflanked.
Limits: wall/embankment height <= 3.0 m above ground, demountable <= 2.25 m; no element
through buildings or the channel; minimum length {min_len} m.
Score = properties protected (double weight in priority areas) minus penalties for properties
newly flooded, wider/deeper flooding elsewhere and downstream rise; must stay within budget.
Respond only with JSON matching the schema."""


def min_length_m(site: SitePack) -> float:
    """Minimum element length from the site grid: 3·dx (AI §3)."""
    return 3.0 * float(site.manifest.grid.dx)


def system_prompt(site: SitePack) -> str:
    """Return the static system prompt with site-specific ``{min_len}`` filled in."""
    min_len = min_length_m(site)
    text = SYSTEM_TEMPLATE.replace("{min_len}", f"{min_len:g}")
    return f"{text}\nSchema: {PROPOSER_SCHEMA}"

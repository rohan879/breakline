"""Static system prompt (AI §3)."""

from __future__ import annotations

import json

from breakline.contracts import ProposerOutput
from breakline.sites.sitepack import SitePack

PROPOSER_SCHEMA = json.dumps(
    ProposerOutput.model_json_schema(), separators=(",", ":"), ensure_ascii=False
)

SYSTEM_TEMPLATE = """You are a flood-defence engineer doing early options appraisal (screening, not design).
You propose schemes made of up to 6 elements in total, using precomputed river-bank alignments
and/or available EA defence-line templates.
Bank element = {kind: wall|embankment|demountable, bank: left|right (looking downstream),
setback_m: one of the allowed setbacks (metres landward of the bank), from_ch_m < to_ch_m
(chainage along that bank from the upstream edge), crest_m_aod}.
Template element = {template_id: an ID listed under EA defence-line templates in the site context,
crest_raise_m: 0.0-0.5 in 0.1 m increments}. A template preserves each constituent's own crest
plus the common raise; never give template coordinates. Each template counts as one element, and
full construction cost applies, including at 0.0 m raise. Put bank elements in elements and
template elements in template_elements; a scheme may use either kind or both.
Physics: water passes around open ends; walls on the bank confine flow and raise levels
upstream and downstream; setting back keeps conveyance; crest must exceed the local peak
water level plus freeboard (0.3-0.6 m) to avoid overtopping; ground must reach the crest
at each end or the defence is outflanked.
Limits: wall/embankment height <= 3.0 m above ground, demountable <= 2.25 m; no bank element
through buildings or the channel; minimum length {min_len} m for bank elements.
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

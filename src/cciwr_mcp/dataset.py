"""Static facts about the CCIWR dataset: coordinates, variables, rules, caveats.

Everything a tool says about the dataset comes from here, so it can be reviewed
in one place.
"""

import math
from dataclasses import dataclass, field

ZARR_PATH = "s3://us-west-2.opendata.source.coop/earthblox/cciwr/data/cciwr.zarr"
# Bound a stalled request instead of letting it hang for minutes. Two retry layers
# multiply: s3fs makes S3FS_ATTEMPTS attempts (default 5), each of which botocore
# may retry. Here: 1 s3fs attempt x 2 botocore attempts, each up to 10 s to connect
# and 15 s per read: about 30 s for a stalled read, 50 s at the very worst.
# S3FS_ATTEMPTS is set on the filesystem in store.py: s3fs takes no such argument.
# total_max_attempts counts the first try; botocore's max_attempts would not.
S3FS_ATTEMPTS = 1
STORAGE_OPTIONS = {
    "anon": True,  # public bucket, no credentials
    "config_kwargs": {
        "connect_timeout": 10,
        "read_timeout": 15,
        "retries": {"total_max_attempts": 2, "mode": "standard"},
    },
}

GHMS = ("cwatm", "jules-es-vn6p3", "miroc-integ-land", "watergap2-2e")
GCMS = ("gfdl-esm4", "ipsl-cm6a-lr", "mpi-esm1-2-hr", "mri-esm2-0", "ukesm1-0-ll")
SSPS = ("ssp126", "ssp370", "ssp585")
HORIZONS = (2030, 2055, 2085)
SEASONS = ("yearly", "DJF", "MAM", "JJA", "SON")

BASELINE_PERIOD = "1985-2014"
HORIZON_PERIODS = {2030: "2016-2045", 2055: "2041-2070", 2085: "2071-2100"}
SSP_LABELS = {
    "ssp126": "SSP1-2.6 (low emissions)",
    "ssp370": "SSP3-7.0 (high emissions)",
    "ssp585": "SSP5-8.5 (very high emissions)",
}
GRID_RESOLUTION_DEG = 0.5

VARIABLES = {
    "qr": "Diffuse groundwater recharge",
    "qtot": "Total runoff",
    "evap_total": "Actual evapotranspiration",
}

# Models that do not provide a variable at all: they are not "possible" members.
# JULES simulates no recharge. CWatM runoff and evapotranspiration are excluded per
# ISIMIP caveat #34 (outputs duplicated or rotated across climate forcings, "do not
# use"); they are NaN in the store from v1.1, and excluded by rule here so that
# results do not depend on the store version. Every variable has 3 GHMs, 15 members.
ISIMIP_CAVEAT_34 = "https://data.isimip.org/caveats/34/"
GHMS_WITHOUT_VARIABLE = {
    "qr": {"jules-es-vn6p3"},
    "qtot": {"cwatm"},
    "evap_total": {"cwatm"},
}

# Low-baseline mask (Döll et al., 2026): a member is excluded at a cell when its
# 1985-2014 baseline is below this value, because a relative change of a
# near-zero quantity is meaningless.
MIN_BASELINE_MM = {"yearly": 5.0, "seasonal": 1.0}

# Minimum ensemble: at least half of the possible members AND at least this many
# hydrological models. Below that, no percentiles are computed.
MIN_GHMS = 2

# A member subset chosen by the user needs at least this many possible members
# for a range: percentiles of 1 to 4 values describe those values, not a spread.
# The full ensemble (15) and one hydrological model with all climate models (5) pass.
MIN_RANGE_MEMBERS = 5

# Short names, for file names
GHM_SHORT = {"cwatm": "cwatm", "jules-es-vn6p3": "jules", "miroc-integ-land": "miroc", "watergap2-2e": "watergap"}
GCM_SHORT = {"gfdl-esm4": "gfdl", "ipsl-cm6a-lr": "ipsl", "mpi-esm1-2-hr": "mpi", "mri-esm2-0": "mri", "ukesm1-0-ll": "ukesm"}

# Share of members that must agree on the direction of change to call it robust
# (simple sign-agreement approach of the IPCC AR6 Atlas).
ROBUST_AGREEMENT = 0.8

PERCENTILES = (10, 25, 50, 75, 90)

# Largest region accepted (degrees of latitude, longitude): about Europe. A single
# aggregate over a larger box mixes opposite climate signals.
MAX_REGION_DEG = (50.0, 80.0)

REGION_CAVEATS = (
    "Regional change is computed per member from area-weighted totals over the box "
    "(future total / baseline total - 1), then summarised across members; it is not "
    "an average of cell percentages, so the wettest parts of the box dominate it.",
    "A box is not a catchment: regional runoff is the water generated inside the box, "
    "not the flow of any river.",
    "Area shares are weighted by cell area over the land cells of the box.",
)

CITATION = (
    "Döll, P., Attard, G., Kneier, F., and Müller, L.: Supporting climate change "
    "adaptation worldwide: a web application for exploring uncertain future "
    "changes in water resources, Geosci. Commun., 9, 473-488, 2026, "
    "https://doi.org/10.5194/gc-9-473-2026. Data: CCIWR, Earth Blox, "
    "https://source.coop/earthblox/cciwr (CC BY 4.0), derived from ISIMIP3b "
    "(https://doi.org/10.48364/ISIMIP.230418.3)."
)

GENERAL_CAVEATS = (
    "Percentiles describe the spread of the model ensemble, not probabilities: "
    "the ensemble is small and its models are not independent.",
    "Climate impacts only: human water use, reservoirs and land use are held "
    "at 2015 levels, so changes in demand or water scarcity are not included.",
    "Values are 30-year means over a 0.5° cell (about 55 km): they say nothing "
    "about year-to-year variability, droughts or floods, and are too coarse "
    "for local decisions on their own.",
    "The near-term window (2016-2045) includes recent years that are "
    "simulated, not observed.",
)

CWATM_EXCLUDED = (
    "CWatM is excluded for this variable: ISIMIP flags its ISIMIP3b runoff and "
    f"evapotranspiration outputs as not to be used (caveat #34, {ISIMIP_CAVEAT_34}). "
    "At most 15 members."
)

VARIABLE_CAVEATS = {
    "qr": (
        "Diffuse recharge only: focused recharge from rivers and lakes is not "
        "included, which matters most in dry regions. Not groundwater levels.",
        "JULES-ES-VN6P3 does not simulate recharge: at most 15 members.",
    ),
    "qtot": (
        "Runoff generated within the cell, not river discharge: a site on a "
        "large river depends on runoff from upstream, which is not routed here.",
        CWATM_EXCLUDED,
    ),
    "evap_total": (CWATM_EXCLUDED,),
}

# Why a model provides no member for a variable: said when a user asks for it.
UNAVAILABLE_REASON = {
    ("qr", "jules-es-vn6p3"): "JULES-ES-VN6P3 does not simulate groundwater recharge",
    ("qtot", "cwatm"): f"CWatM runoff is excluded per ISIMIP caveat #34 ({ISIMIP_CAVEAT_34})",
    ("evap_total", "cwatm"): f"CWatM evapotranspiration is excluded per ISIMIP caveat #34 ({ISIMIP_CAVEAT_34})",
}

SUBSET_CAVEAT = (
    "Members restricted at the user's request: this is not the full ensemble. A subset's "
    "range is narrower because it leaves models out, not because the projection is more certain."
)
SINGLE_GHM_CAVEAT = (
    "One hydrological model: the spread covers climate-model uncertainty only, "
    "not hydrological-model uncertainty."
)
SINGLE_GCM_CAVEAT = (
    "One climate model: the spread covers hydrological-model uncertainty only, "
    "not climate-model uncertainty."
)


SEASON_MONTHS = {"DJF": "December-February", "MAM": "March-May", "JJA": "June-August", "SON": "September-November"}
NORTHERN_SEASON = {"DJF": "winter", "MAM": "spring", "JJA": "summer", "SON": "autumn"}
SOUTHERN_SEASON = {"DJF": "summer", "MAM": "autumn", "JJA": "winter", "SON": "spring"}
TROPIC_LAT = 23.44


def season_description(season: str, south: float | None = None, north: float | None = None) -> str:
    """Name a season for the latitudes it applies to (a point: south = north).

    Seasons are calendar months, so JJA is summer in the north and winter in the
    south; in the tropics, temperate seasons do not apply.
    """
    if season == "yearly":
        return "annual total"
    months = SEASON_MONTHS[season]
    both = f"{NORTHERN_SEASON[season]} in the Northern Hemisphere, {SOUTHERN_SEASON[season]} in the Southern"
    if south is None or north is None:
        return f"{months}: {both}"
    if south >= TROPIC_LAT:
        return f"{months} ({NORTHERN_SEASON[season]} here)"
    if north <= -TROPIC_LAT:
        return f"{months} ({SOUTHERN_SEASON[season]} here)"
    if -TROPIC_LAT < south and north < TROPIC_LAT:
        return f"{months} (in the tropics: not a temperate summer or winter)"
    return f"{months}: {both}"


def baseline_units(season: str) -> str:
    return "mm/yr" if season == "yearly" else "mm per season"


def min_baseline_mm(season: str) -> float:
    return MIN_BASELINE_MM["yearly" if season == "yearly" else "seasonal"]


def possible_ghms(variable: str) -> tuple[str, ...]:
    missing = GHMS_WITHOUT_VARIABLE.get(variable, set())
    return tuple(g for g in GHMS if g not in missing)


def n_possible(variable: str) -> int:
    """Members that can exist for a variable: GHMs that simulate it x GCMs."""
    return len(possible_ghms(variable)) * len(GCMS)


def half(n: int) -> int:
    """At least half of n possible members, rounded up: 8 of 15, 3 of 5."""
    return math.ceil(n / 2)


def min_members(variable: str) -> int:
    """At least half of the possible members (rounded up): 8 of 15."""
    return half(n_possible(variable))


@dataclass(frozen=True)
class MemberSubset:
    """The members a query uses: the full ensemble, or a subset the user chose.

    ghms holds only the requested models that provide the variable; dropped_ghms
    the requested ones that do not, with the reason. It can be empty: the caller
    then refuses the query (see empty_reason).
    """

    variable: str
    ghms: tuple[str, ...]
    gcms: tuple[str, ...]
    ghms_requested: bool = False  # the user restricted the hydrological models
    dropped_ghms: dict[str, str] = field(default_factory=dict)

    @property
    def filtered(self) -> bool:
        """False when the subset is the full ensemble, however it was asked for."""
        return self.ghms != possible_ghms(self.variable) or self.gcms != GCMS

    @property
    def n_possible(self) -> int:
        return len(self.ghms) * len(self.gcms)

    @property
    def single_ghm(self) -> bool:
        return self.filtered and len(self.ghms) == 1

    @property
    def single_gcm(self) -> bool:
        return self.filtered and len(self.gcms) == 1

    @property
    def min_ghms(self) -> int:
        """The 2-GHM rule is waived only when the user restricted to one GHM."""
        return 1 if self.ghms_requested and self.single_ghm else MIN_GHMS

    def empty_reason(self) -> str | None:
        if self.ghms:
            return None
        why = "; ".join(f"{g}: {r}" for g, r in self.dropped_ghms.items())
        return (
            f"No member left for {self.variable}: {why}. Hydrological models that provide "
            f"{self.variable}: {', '.join(possible_ghms(self.variable))}."
        )

    def caveats(self) -> list[str]:
        if not self.filtered:
            return []
        return [
            SUBSET_CAVEAT,
            *([SINGLE_GHM_CAVEAT] if self.single_ghm else []),
            *([SINGLE_GCM_CAVEAT] if self.single_gcm else []),
        ]

    def label(self) -> str:
        """One sentence for markdown, chart and map headers."""
        def which(chosen, every, kind):
            if chosen == every:
                return f"all {len(every)} {kind}s"
            return f"{kind}{'s' if len(chosen) > 1 else ''} {', '.join(chosen)}"

        text = (
            f"Members restricted to {which(self.ghms, possible_ghms(self.variable), 'hydrological model')} "
            f"and {which(self.gcms, GCMS, 'climate model')}: {self.n_possible} possible members, "
            f"not the full ensemble of {n_possible(self.variable)}."
        )
        if self.dropped_ghms:
            text += " Dropped: " + "; ".join(f"{g} ({r})" for g, r in self.dropped_ghms.items()) + "."
        return text

    def file_suffix(self) -> str:
        """'' for the full ensemble, else e.g. '_watergap' or '_watergap_gfdl+ukesm'."""
        if not self.filtered:
            return ""
        parts = []
        if self.ghms != possible_ghms(self.variable):
            parts.append("+".join(GHM_SHORT[g] for g in self.ghms))
        if self.gcms != GCMS:
            parts.append("+".join(GCM_SHORT[g] for g in self.gcms))
        return "_" + "_".join(parts)

    def to_dict(self) -> dict:
        return {
            "ghms": list(self.ghms),
            "gcms": list(self.gcms),
            "n_possible": self.n_possible,
            "dropped_ghms": dict(self.dropped_ghms),
            "single_ghm": self.single_ghm,
            "single_gcm": self.single_gcm,
            "label": self.label(),
        }


def member_subset(variable: str, ghms=None, gcms=None) -> MemberSubset:
    """The members to use. None means all; names are put in dataset order,
    duplicates removed, and models that do not provide the variable dropped."""
    requested = set(ghms) if ghms is not None else set(GHMS)
    possible = possible_ghms(variable)
    return MemberSubset(
        variable=variable,
        ghms=tuple(g for g in possible if g in requested),
        gcms=tuple(g for g in GCMS if gcms is None or g in set(gcms)),
        ghms_requested=ghms is not None,
        dropped_ghms={g: UNAVAILABLE_REASON[(variable, g)] for g in GHMS if g in requested and g not in possible}
        if ghms is not None else {},
    )


def describe() -> dict:
    """What dataset_info returns: the dataset, its rules and its limits."""
    return {
        "name": "CCIWR: Climate Change Impact on Water Resources",
        "summary": (
            "Multi-model ensemble of projected changes in water resources over all "
            "global land areas: 4 global hydrological models (GHMs) driven by 5 "
            "bias-adjusted CMIP6 climate models (GCMs) under 3 emission scenarios, "
            "from ISIMIP3b. Values are 30-year means compared with 1985-2014."
        ),
        "ensemble": (
            "A member is one hydrological model driven by one climate model. Each "
            f"variable has {n_possible('qr')} members per scenario: {len(possible_ghms('qr'))} of the "
            f"{len(GHMS)} hydrological models x {len(GCMS)} climate models. Which ones depends on the "
            "variable: JULES-ES-VN6P3 simulates no recharge (qr), and CWatM runoff and "
            "evapotranspiration (qtot, evap_total) are excluded per ISIMIP caveat #34. "
            "Members share models, so they are not independent: 15 members are not 15 models."
        ),
        "variables": {
            name: {
                "description": desc,
                "max_members": len(possible_ghms(name)) * len(GCMS),
                "caveats": list(VARIABLE_CAVEATS[name]),
            }
            for name, desc in VARIABLES.items()
        },
        "scenarios": SSP_LABELS,
        "periods": {"baseline": BASELINE_PERIOD, **{str(h): p for h, p in HORIZON_PERIODS.items()}},
        "seasons": list(SEASONS),
        "season_note": (
            "Seasons are calendar months (DJF = December-February, ...): JJA is summer in the "
            "Northern Hemisphere but winter in the Southern. Results name each season for the "
            "location in season_description."
        ),
        "hydrological_models": list(GHMS),
        "climate_models": list(GCMS),
        "grid": f"{GRID_RESOLUTION_DEG}° regular latitude/longitude (about 55 km at the equator), land only",
        "units": {
            "change": "% relative to the 1985-2014 baseline",
            "baseline": "mm/yr for 'yearly', mm per season for DJF/MAM/JJA/SON",
        },
        "rules": {
            "masking": (
                f"A member is excluded at a cell when its baseline is below "
                f"{MIN_BASELINE_MM['yearly']} mm/yr (yearly) or {MIN_BASELINE_MM['seasonal']} mm "
                "per season: relative changes of near-zero quantities are meaningless."
            ),
            "minimum_ensemble": (
                f"Percentiles only with at least half of the possible members and at least "
                f"{MIN_GHMS} hydrological models; otherwise individual members are returned "
                "with insufficient_members = true."
            ),
            "statistics": (
                f"Percentiles {', '.join(f'P{p}' for p in PERCENTILES)} over GHM x GCM members, "
                "linear interpolation, never pooled across scenarios."
            ),
            "agreement": (
                f"'robust' when at least {ROBUST_AGREEMENT:.0%} of members agree on the "
                "direction of change (IPCC AR6 Atlas sign-agreement approach)."
            ),
            "regions": (
                f"Boxes of up to {MAX_REGION_DEG[0]:g}° latitude x {MAX_REGION_DEG[1]:g}° longitude, "
                "not crossing the 180° meridian. " + REGION_CAVEATS[0]
            ),
            "member_filter": (
                "Optional ghms / gcms restrict an analysis to chosen models; the full ensemble is the "
                "default and the recommended choice. Possible members are the chosen models that "
                "provide the variable x the chosen climate models, and every rule applies relative "
                f"to them. The {MIN_GHMS}-hydrological-model rule is waived only when the user chose a "
                f"single hydrological model; a subset needs at least {MIN_RANGE_MEMBERS} possible "
                "members for a range. Results say which members were used and what the subset leaves out."
            ),
        },
        "general_caveats": list(GENERAL_CAVEATS),
        "citation": CITATION,
    }


def describe_markdown(info: dict) -> str:
    lines = [f"### {info['name']}", info["summary"], info["ensemble"], "", "Variables:"]
    for name, v in info["variables"].items():
        lines.append(f"- `{name}`: {v['description']} (up to {v['max_members']} members)")
        lines += [f"  - {c}" for c in v["caveats"]]
    lines += [
        "",
        "Scenarios: " + "; ".join(f"`{k}` {v}" for k, v in info["scenarios"].items()),
        "Periods: baseline " + info["periods"]["baseline"] + "; "
        + "; ".join(f"`{h}` = {p}" for h, p in info["periods"].items() if h != "baseline"),
        "Seasons: " + ", ".join(f"`{s}`" for s in info["seasons"]) + ". " + info["season_note"],
        "Hydrological models: " + ", ".join(info["hydrological_models"]),
        "Climate models: " + ", ".join(info["climate_models"]),
        f"Grid: {info['grid']}",
        f"Units: change in {info['units']['change']}; baseline in {info['units']['baseline']}",
        "",
        "Rules applied by the tools:",
        *[f"- {k.replace('_', ' ').capitalize()}: {v}" for k, v in info["rules"].items()],
        "",
        "Caveats:",
        *[f"- {c}" for c in info["general_caveats"]],
        "",
        f"Source: {info['citation']}",
    ]
    return "\n".join(lines)

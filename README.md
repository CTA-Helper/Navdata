# CTA NavData

Builds the navigation database behind [CTA Helper](../CTA%20Helper), an app that
applies the cold temperature altitude corrections described in
[AIP ENR 1.8](https://www.faa.gov/air_traffic/publications/atpubs/aip_html/part2_enr_section_1.8.html).

For a given AIRAC cycle the generator downloads four FAA sources, merges them,
and writes a single JSON document that is published as a GitHub Release asset.

| Source | What it provides |
| --- | --- |
| [CIFP](https://www.faa.gov/air_traffic/flight_info/aeronav/digital_products/cifp/) | Airport elevations, and every approach procedure's fixes and published altitudes (ARINC 424-18) |
| [Cold Temperature Airports](https://aeronav.faa.gov/d-tpp/Cold_Temp_Airports.pdf) | The restriction temperature and affected segments for each CTA |
| [d-TPP metafile](https://www.faa.gov/air_traffic/flight_info/aeronav/digital_products/dtpp/) | Official approach names and approach plate URLs |
| [NASR subscription](https://nfdc.faa.gov/xwiki/bin/view/NFDC/28+Day+NASR+Subscription) | Each airport's site number, ICAO code, and associated city and state |

## Identifying an airport

Every code an airport goes by is reassigned from time to time — in cycle 2607
Palm Beach became `DJT`/`KDJT`, taking its location identifier, its ICAO code
and its name with it. So each airport is published with the `siteNumber` that
FAA Form 5010 files the facility under, which does not move, and which is the
only identifier a saved favorite can safely be pinned to.

A site number takes the form `03555.A`: five digits, the sequence number the FAA
inserts a new facility with rather than renumbering its neighbours, and the
facility type letter. About a third are numbered fractionally, like `00218.12A`,
so the sequence is part of the identifier and not decoration.

`icaoIdentifier` is null for the roughly one airport in four holding no ICAO
code, rather than echoing the FAA identifier — a consumer deriving a METAR
station id needs to know that `00R` has no ICAO code so that it asks for `K00R`.

`city`, `state` and `stateName` come from NASR, which is the only source that
gives the two-letter postal code for airports outside the states: the d-TPP
files all of them under a placeholder `XX`. The six airports in the freely
associated states — Majuro, Chuuk, Pohnpei, Koror, Kosrae and Yap — have no
postal code in any source, so theirs are null.

## Usage

```console
cta-navdata --cycle current --output ./out
```

| Option | Description | Default |
| --- | --- | --- |
| `--cycle` | `current`, `next`, or a date in the cycle | `current` |
| `--output` | Where to write the data files | current directory |
| `--cache` | Where to cache the downloaded sources | `.cache` |
| `--previous-manifest` | Last cycle's manifest, for the drift check | — |
| `--print-cycle` | Print the effective date and exit, fetching nothing | off |

`--print-cycle` lets CI work out the target cycle before deciding whether to run
the full pipeline.

## What the data supports

ENR 1.8 corrections all take the same form: look up the reported temperature
against the height above the airport, round the result, and add it to the
published altitudes of the affected segment. Every input to that except the
temperature is in this file.

Each approach carries a `referenceAltitudes` block giving the altitude each
method enters the ICAO table with:

```jsonc
"referenceAltitudes": {
  "allSegments":  { "altitude": 6200,  "source": "faf" },
  "initial":      { "altitude": 9400,  "source": "if" },
  "intermediate": { "altitude": 6200,  "source": "faf" },
  "final":        { "altitude": null,  "source": "pilotEntered" },
  "missed":       { "altitude": 12000, "source": "missedHolding" }
}
```

Each fix is then tagged with the `segment` it falls in and whether it is
`correctable`, so an app can apply a segment's correction to exactly the
altitudes ENR 1.8 says it applies to.

The ICAO Cold Temperature Error Table itself is deliberately **not** included —
this file holds only FAA-sourced data, and the app owns the table.

### Approach minima are not here

ARINC 424 does not publish DA or MDA, and no machine-readable FAA source does
either. The final segment reference is therefore always `null` with a source of
`pilotEntered`; the pilot must read the minima off the plate, which is what
`chartUrl` links to.

### Where a reference is unavailable

About 4% of procedures — mostly RNAV (RNP) and VOR — code no intermediate fix,
so their initial and intermediate references come back `null` with a source of
`unavailable` rather than a guess. The All Segments Method needs only the FAF
altitude, so it still applies.

### What is not corrected

SID, ODP and STAR altitudes are never corrected (ENR 1.8 5.c), so departures and
arrivals are not in this file. Two published altitudes that do appear are also
never corrected, and are marked `"correctable": false`:

- the runway threshold crossing altitude coded at the missed approach point,
  which is derived from the threshold crossing height rather than published as a
  procedure altitude
- the climb and intermediate altitudes along the missed approach, since the
  missed correction is added to the final holding altitude only
  (ENR 1.8 5.f.2.1.4)

## Distribution

Each cycle is published as a release tagged with its effective date, with two
stable filenames so an app can always fetch the newest:

- `cta-navdata.json.gz` — the data, roughly 30 MB expanding from a 1.3 MB
  download
- `manifest.json` — cycle dates, counts and a SHA-256, cheap to poll for a new
  cycle

```console
curl -L -o cta-navdata.json.gz \
  https://github.com/CTA-Helper/Navdata/releases/latest/download/cta-navdata.json.gz
```

This release is stage A of a two-stage pipeline. Stage B,
[NavDataDistribution](https://github.com/CTA-Helper/NavDataDistribution), runs
an hour after this repository's daily publish run: it builds each new release into
the prebuilt SwiftData store CTA Helper downloads, and publishes that to R2. The
app imports this JSON itself only when no store is published for the cycle, so
the JSON's shape is shared with NavDataDistribution's `NavDataSchema` wire types,
and a change to it needs a matching change there.

## Validation

Scraping a PDF fails silently: if the table shifts, extraction still returns
rows, just with the X marks against the wrong segments. So every row is read
twice — once from the extracted cells and once from the geometry of the X glyphs
— and the two must agree exactly. Further gates check that the list's validity
window covers the cycle, that every listed airport still in NASR survives into
the output with an elevation, that every approach resolves a FAF and a missed holding altitude,
and that the database has not changed size implausibly since last cycle.

The list is reissued less often than the cycle, so it can name an airport the FAA
has since closed. A civil airport missing from NASR is omitted, and named in the
log, unless NASR flags an unlisted facility with the same restriction temperature:
that may be the same airport under a new code, so the run fails instead.

If any gate fails the run publishes nothing and opens an issue with the
diagnostics attached. Consumers stay on the last good cycle rather than
receiving something subtly wrong.

## Development

The project uses pyenv and ruff.

```console
pyenv virtualenv 3.13 cta-navdata && pyenv local cta-navdata
pip install -e . ruff pytest
ruff check --fix && ruff format && pytest
```

The tests run against checked-in excerpts of the real sources.
`test_segments.py` asserts the worked example published in ENR 1.8 6.a —
Missoula's RNAV (GPS) Y RWY 12 — which names the altitude of every fix it
corrects and so pins the classifier end to end.

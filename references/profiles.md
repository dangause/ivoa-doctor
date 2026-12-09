# Tailoring the assessment to the archive

The profile decides which standards apply, which samples to take, and which absences are
findings. Build the profile from evidence (registry record, table names and descriptions,
documentation, a few sampled rows), then use the matching sections below. Most archives
combine several profiles; take the union and say which parts of the archive each applies to.

Everything below is a prompt for what to look at, written from general practice. None of
it is a requirement. Requirements come from the documents, read at run time
(`standards.md`). Document names in `code` are short names to pass to
`ivoa_standards.py status`; their status must be checked, especially the extensions.

## Writing the profile

State, with the source of each statement:

- Wavelength or energy regimes and messengers; facilities and instruments.
- Kinds of holdings: raw or uncalibrated data, calibrated data, visibilities, images, cubes,
  spectra, time series, event lists, catalogs, simulations, ancillary products.
- Processing levels on offer (instrument-native, pipeline-calibrated, science-ready,
  high-level or contributed products).
- Scale, if metadata gives it: number of collections, tables, rows.
- Access model: public, proprietary periods, authentication.
- Who uses it and how (interactive portal, scripted access, other data centres), where the
  documentation says.

Then list, for this profile: standards that apply, standards that do not apply (with the
reason), and draft extensions worth a mention.

## Applies to every archive with a TAP service

`TAP`, `ADQL`, `TAPRegExt`, `VOSI`, `DALI`, `UWS`, `VOTable`, `VODataService`, `RegTAP`
(for the registry record), `UCD`, `VOUnits`. Look at:

- VOSI endpoints present and well-formed; capabilities consistent with behaviour.
- Table and column metadata quality: descriptions, units, UCDs, datatypes, indexed flags,
  foreign keys. This is what generic clients and LLM-driven tools depend on.
- `/examples`, and whether the examples run as written (try one or two cheap ones).
- Registry record: exists, current, tableset included, matches the live service.
- Sync and async behaviour on one trivial query each; declared limits.
- Notes worth consulting for best practice: registering tables (`TableReg`), capabilities
  usage (`caproles`), client identification (`softid`), user-defined function catalogue
  (`udf-catalogue`), data origin metadata (`DataOrigin`).

## Observational archive (any regime)

`ObsCore` is the centre: discovery of datasets across archives. Also `DataLink`, `SODA`,
`SIA` (version 2 serves ObsCore-shaped metadata), `discovercollections`. Look at:

- ObsCore present, declared, named and typed as the REC says; mandatory columns.
- Row granularity, identifier uniqueness, calibration levels, product types (see
  `probing.md` section 5).
- The path from a row to bytes: direct, DataLink, landing page. Whether related files are
  reachable (calibration, auxiliary, previews, provenance).
- Spatial footprints (`s_region`) and whether spatial queries work in practice.
- Coverage: is everything the archive holds described in ObsCore, or only some collections
  or some processing levels? Absent raw data or absent high-level products are worth
  stating either way.
- If the archive has a native model (for example a CAOM-based one, `CAOM`), how ObsCore is
  derived from it and what is lost.

## Radio interferometry

- Product kinds: visibilities (raw and calibrated), images, spectral cubes, calibration
  tables. Check how visibility data is typed and at what calibration level it is described.
- Row granularity is the usual surprise: per scan, per execution block, per spectral
  window, per source, per project. It determines whether ObsCore queries return usable
  units of data. Say what a user would have to do to get from a row to a dataset.
- Spectral axis: ObsCore declares spectral bounds as wavelength in metres. Check that
  `em_min`/`em_max` are really wavelengths, ordered, and consistent with any native
  frequency columns in the same row.
- Spatial axis: `s_resolution` and `s_fov` depend on frequency and configuration; see what
  is stored and whether it is plausible for the array.
- Polarisation states; `t_exptime` meaning (on-source or total); `access_estsize` for very
  large measurement sets.
- Large products: DataLink with per-file links, and SODA or other server-side cutouts on
  cubes, matter more here than for small-file archives.
- Draft extension: `ObsCoreExtensionForRadioData` (uv coverage, array configuration,
  largest angular scale, frequency-dependent resolution). Check its status and current
  column names at run time; report an existing implementation against both the draft it
  matches and the current one; present adoption as an opportunity with the document's
  status stated. `P regtap utype radio` shows who has implemented it.
- Related Note: `RadioVOImp` (review of radio services in the VO).

## Single-dish radio, pulsar and transient radio data

As above for spectral and polarisation conventions. Additional kinds: on-the-fly maps,
spectra, dynamic spectra, time series, folded or search-mode pulsar data. Product typing is
often forced into ill-fitting values; compare with the product-type vocabulary as served
now and with what the applicable document version allows. Check `ObsCoreTimeExtension` and
the radio extension for relevant columns, with their statuses.

## Optical and infrared imaging and spectroscopy

- `SIA` (both major versions are still deployed; check which is offered and registered),
  `SSA` for spectra, `SODA` for cutouts, `HiPS` and `MOC` for progressive surveys and
  coverage.
- Footprints as polygons; pixel scale and image dimensions (`s_xel*`, `s_pixel_scale`
  where present); filter or bandpass naming alongside `em_min`/`em_max`.
- Spectra: resolving power, spectral coverage, flux calibration status; whether spectra are
  available in a VO-readable form.
- Previews and thumbnails through DataLink (`#preview`).
- Survey releases: versioned collections, release identifiers, and whether old releases
  stay addressable.

## High-energy (X-ray, gamma-ray) and other event-based archives

- Product kinds: event lists, images, spectra with responses, light curves, source
  catalogs. Event lists are the primary product; check how they are typed.
- Spectral bounds are still declared as wavelength in metres in ObsCore; check conversions
  from energy and the ordering of bounds.
- Time: resolution, good time intervals, exposure versus elapsed time.
- Response and auxiliary files (ARF, RMF, exposure maps, background) should be reachable
  from the dataset, typically via DataLink; check the semantics terms used.
- Draft: `HighEnergyObsCoreExt` and related notes. Check status at run time; opportunity
  class only.
- Mission archives often predate the VO and expose rich native interfaces; note what is
  reachable only outside VO protocols.

## Time-domain archives

Light curves, time series, alerts. `ObsCoreTimeExtension` (check status), time-series
representation notes, `t_resolution`, `t_xel`, time scale and reference position. Check
whether a time series is a product (ObsCore row) or rows in a table (TAP catalog), and
whether both are discoverable.

## Catalog and survey-table services

ObsCore is usually not applicable (say so; no finding). The assessment is about the tables:

- Metadata completeness per column: description, unit, UCD, and sensible datatypes. Count
  the gaps from the saved `/tables` document rather than by query.
- Positions: which columns carry `pos.eq.ra;meta.main` and `pos.eq.dec;meta.main`; indexed
  positional access; ADQL geometry support and whether it uses the indexes (one small cone).
- Cross-match support: table upload, declared upload limits.
- Cone search (`ConeSearch`; a version 2 is in draft, check `SCS2` status) per main table,
  registered with a tableset.
- Table size and limits: `nrows` in metadata, declared output limits, behaviour at the
  limit (overflow flag).
- HiPS catalogues or MOC coverage where surveys are large.
- Registry: one record with all tables, or per-table records (`TableReg` Note); searchable
  by UCD and description from registry clients.
- Provenance of the catalog: `DataOrigin` Note.

## Solar system and planetary data

`EPNTAP` instead of ObsCore: an `epn_core` table per service, with its own mandatory
parameters. Check the EPN-TAP version declared and judge against that.

## Spectral line and atomic or molecular data

`SLAP` (a new major version is in draft; check), line lists in TAP. Not relevant to most
archives; mention only if the archive serves such data.

## Simulations and theory

Different standards family. Say that this skill's probes cover TAP metadata only for such
services and scope the report accordingly.

## Multi-mission data centres

Heterogeneity is the main risk to the assessment itself. Sample at least three contrasting
collections and report per collection. State clearly which statements are about the common
infrastructure (TAP service, metadata, registry) and which are about particular
collections. Do not extrapolate from the collections sampled to the hundreds not sampled.

## Things that are not findings

- A standard that does not fit the holdings is absent (no SSA at an archive with no
  spectra; no ObsCore at a pure catalog service).
- A draft extension has not been adopted.
- Proprietary data requires authentication.
- A richer native interface exists beside the VO one. (It becomes relevant only where the
  VO interface omits something users need.)

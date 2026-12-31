# Open Garden Planner Wiki

Open Garden Planner is a free desktop application for precision garden planning.
It combines a 2D canvas, plant records, garden tasks, exports, and a 3D view lit by the
same sun as the plan, with shadows and hours-of-sun maps for the garden's own place and
time zone.
The in-app Garden Assistant answers questions about the open plan with read-only access;
choose and configure a provider in Preferences.
For a roof terrace or balcony, right-click empty space in 2D or 3D and choose
**Surroundings**. Pick meadow, paving or gravel and enter the height above ground.
The same control is in **Edit** and in **Properties** when nothing is selected.
Choose metric or imperial lengths and areas, litres or US quarts and gallons for container volumes, and a per-quantity profile for temperature, precipitation and harvest mass (including a provisional Canada mixed preset).
Browse plant categories with name and trait filters and scroll through the results.
Place named reference points for snapping and measurement. Choose French in View → Language.

## Start here

- [Installation](Installation): download, verify, and install the application.
- [Roadmap](Roadmap): current work and shipped status.
- [Architecture](Architecture): the main subsystems and detailed technical documentation.
- [Contributing](Contributing): development and contribution guidance.
- [Download statistics](https://cofade.github.io/open-garden-planner/): UTC installer-download
  bars grouped by day, week, month or year. Historical and gap estimates are labelled;
  the counters include bots and retries and do not represent unique users.

## Current status

Latest release: [v1.55.20](https://github.com/cofade/open-garden-planner/releases/latest).
Phases 1–15 and Phase 17 are complete. Phase 16, Platform & Community, is future work.

The [canonical roadmap](https://github.com/cofade/open-garden-planner/blob/master/docs/roadmap.md)
owns current work and delivery status. [Open issues](https://github.com/cofade/open-garden-planner/issues)
own the work list. See the roadmap's "Current work" section for the active themes and issue pointers.

Canvas editing contracts are documented in the
[canvas concepts](https://github.com/cofade/open-garden-planner/blob/master/docs/08-crosscutting-concepts/README.md#8917-handles-sit-on-the-outline-the-grid-lies-under-the-objects-790-793):
object geometry drives snap/alignment, editing handles follow screen size, and
plan text has a stable physical size across screen resolutions.

## Community

- [Discussions](https://github.com/cofade/open-garden-planner/discussions): public questions and ideas.
- [Issues](https://github.com/cofade/open-garden-planner/issues): bugs and confirmed tasks.
- [Code of Conduct](https://github.com/cofade/open-garden-planner/blob/master/CODE_OF_CONDUCT.md): behaviour and abuse reporting.
- [Security](https://github.com/cofade/open-garden-planner/blob/master/SECURITY.md): private vulnerability reports.
- [Accessibility](https://github.com/cofade/open-garden-planner/blob/master/ACCESSIBILITY.md): current support and known barriers.
- [Repository](https://github.com/cofade/open-garden-planner) and [licence](https://github.com/cofade/open-garden-planner/blob/master/LICENSE).

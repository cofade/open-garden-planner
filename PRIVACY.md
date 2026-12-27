# Privacy statement - Open Garden Planner

Last updated: 16 December 2026

**Open Garden Planner itself sends nothing to its developer.** It has no account, no
telemetry, no analytics, no advertising and no crash reporting of its own. Your plans,
settings and logs stay on your computer unless you use one of the online features or
connect an AI assistant, both described below.

If you installed the app from the Microsoft Store, Microsoft may give the developer
aggregated download and usage statistics and crash reports, depending on your Windows diagnostic-data
settings. That is Microsoft's reporting, covered by
[Microsoft's privacy statement](https://privacy.microsoft.com/privacystatement); the app
does not send it.

## What stays on your computer

- **Plan files** (`.ogp`) are saved where you choose. **Autosaves** are written next to the
  plan file (`~autosave_<name>.ogp`), or to your temp folder for a plan that was never saved.
- **Settings** are kept in your user registry. **Logs, caches and downloaded weather data**
  are kept in your user profile (`AppData`). **Your own library** - custom plants,
  seed inventory, custom companion rules, guild templates, plan templates and plant lists - is
  kept next to your plans in the Documents folder (`Documents\Open Garden Planner\Library`).
  On the first start after updating from a version that kept those files in `AppData`, they
  are copied into the Documents folder; the old files stay behind as a backup and are never
  deleted by the copy. The folder carries a short `README.txt`. **File > Export library...**
  writes the same library into one `.ogplib` file wherever you choose, and **File > Import
  library...** merges such a file back in (existing entries are kept, not replaced). Deleting
  the Library folder deletes those library items from the app.
- **Microsoft Store version:** Windows keeps the settings and the files the Store version
  creates in `AppData` inside the app's own package folder
  (`%LOCALAPPDATA%\Packages\<package folder>\LocalCache`) and **deletes them when you
  uninstall the app** - that covers settings, logs and caches, not your library, plan files or their
  autosaves: the library in Documents and the plans are outside the package and survive an
  uninstall. An exported `.ogplib` file stays wherever you saved it. Files left in `AppData`
  by an earlier GitHub installation are not touched by a Store install or uninstall; the
  app only reads them once to copy the library into Documents.

## When the app goes online

Only the features below connect to the internet. Each connection goes directly from your
computer to the provider named; the developer is not involved and receives nothing
(GitHub publicly counts downloads of its release files; that count is all the developer
sees). Like
every internet connection, each one shows the provider your IP address.

| Feature | Provider | What is sent | When |
| --- | --- | --- | --- |
| Weather forecast and frost alerts | [Open-Meteo](https://open-meteo.com/en/terms) | Latitude and longitude of the plan's location | When the calendar requests a forecast for the plan or an assistant with editing enabled requests a refresh. Reading a held forecast sends nothing |
| Frost dates and hardiness zone | [Open-Meteo](https://open-meteo.com/en/terms) (historical archive) | Latitude and longitude of the location you look up | When you click *Lookup from Coordinates* in the location dialog or an assistant with editing enabled looks up the climate at supplied coordinates |
| Satellite background | [Google Maps Platform](https://policies.google.com/privacy) | The address or place you type into the map's search box (sent while you type), your Windows language and region, the map area you view or import, and your own Google Maps API key | Only when you open the satellite import with your own API key, or when an AI assistant you allowed to edit the plan loads one (the map area only, no search box) |
| Address lookup for the plan's georeference | [Google Maps Platform](https://policies.google.com/privacy) (Geocoding) | The address you type in *Set Georeference* and your own Google Maps API key | Only when you have turned on *Allow address lookup* in the preferences (off by default) and click *Look up*; no AI assistant can start it |
| Online plant search | [Trefle](https://trefle.io), [Perenual](https://perenual.com), [Permapeople](https://permapeople.org) | Your search term and, where needed, your own API key | Only when you search the online plant database, or when an AI assistant you allowed to edit the plan searches it or applies a result |
| Plant thumbnail download | Image hosts returned by plant providers (e.g. Wikimedia Commons, Perenual, Permapeople) | The image URL the provider returned | When viewing plant details that include a thumbnail image |
| Companion plants | [Permapeople](https://permapeople.org) | The selected plant's scientific name (or common name) and, where needed, your own API key | Only when you click *Fetch from Permapeople* or *Refresh* in the companion panel, or when an AI assistant you allowed to edit the plan fetches companion data |
| Update check (GitHub download only) | [GitHub](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement) | A request for the latest release; if you click *Download & Install*, the download of the new installer | When the version installed from GitHub starts. The Microsoft Store version does not check GitHub; the Store updates it |

Links in the app (for example to Wikipedia or a plant database) open in your web browser;
what that site receives is between you and that site.

## AI assistants

The built-in Agent API is on by default and listens on `127.0.0.1` only, so other computers
cannot reach it. An AI assistant **you connect** to it (*Help > Connect AI Assistant...*, or
by hand) can read your whole plan - including its location, plants, tasks and notes. It
can change the plan, save it and export it to files on your computer only if you turn on
*Allow AI assistants to edit the plan* in the preferences; only then can it also start the
forecast and climate requests above, or use your keys for an online plant search,
a companion fetch or a satellite import
(each request counts against that key's quota, and a satellite import can be billed by
Google). It never sees the keys themselves, the Agent API settings or address lookup consent. Only you can submit an address for geocoding. What
the assistant then sends to its own provider is decided by that assistant, under its
provider's privacy terms, not by Open Garden Planner.

The *Connect AI Assistant* dialog runs the command-line tools of the assistants it finds on
your computer to detect them. Connecting one runs that tool or writes Open Garden Planner's
local address - with the access token, if AI editing is on - into that assistant's
configuration file; those entries stay when you uninstall Open Garden Planner. **Claude
Desktop is only detected and is never written to**: it cannot reach a local server, so the
dialog offers no connection for it and no Claude Desktop file is created or changed. You can
turn the Agent API off in the preferences.

## Questions and changes

Ask in the project's issue tracker: <https://github.com/cofade/open-garden-planner/issues>.
Changes to this statement are visible in this file's history in the repository.

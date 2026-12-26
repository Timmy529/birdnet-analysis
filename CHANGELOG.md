# Changes

## 1.2.0

- The node is the single source for what isn't archived: over SSH, corrections (and undoing them) are now written to it a few seconds after your last change, or when it is back. **Corrections that were still waiting are written too.** Settings can turn this off. Nodes without an SSH login still wait for your yes, because it can't be undone there.
- **Archive** (was Offload) is one step: copy a period, check every record and every clip by checksum, and only then clear it from the node. If anything differs, nothing is cleared.
- Archiving a period again adds to its file instead of replacing it.
- Fixed: undoing the renaming of an archived detection no longer puts it back on the node, and "since the last sync" no longer skips hours after an older period was synced or archived.
- Fixed: a setting, or a card you had just hidden, could come back when the page was reloading at that moment.

## 1.1.0

- **Around you**, a new page: birds heading your way on migration, birds others near you hear and you don't, and unusual sightings. From BirdWeather, and from the Cornell Lab's eBird if you add your own free key. Off until you switch it on.
- Dashboards: drag cards to move them and pull their corner to resize them, by mouse, finger or keyboard. Every card has options for how it is shown, its period, node and title.
- New cards: one number, your own chart, birds to watch, bird families, a note, and the ones from Around you. Charts from Explore can be put on a dashboard.
- Hide what you don't want to see: pages, filters, pictures, reminders and single cards. Settings brings them back.
- The rarity score counts it as evidence when others near you reported the bird lately.

## 1.0.0

The first version.

- Reads any number of BirdNET-Pi nodes over the network, or a `birds.db` file, and unifies them. The same bird heard by several nodes counts once, within a number of seconds you choose.
- Dashboards you can arrange, species pages with Wikipedia pictures, trends, and an Explore page for your own questions.
- Review and fix: confirm, change or declassify detections one by one, in bulk or by rule, and write it to the node's own database. Changes can be undone; only a declassification written without SSH is final on the node.
- Two-week forecast, rarity and evidence scores, twin days, and the area's history from GBIF.
- Sync for a period, by node or all together. Offload old periods to this computer and free up the node.
- Update button in Settings.

<p align="center">
  <b>Know which partner, host or post sent people to your page.</b>
</p>

<p align="center">
  <img alt="Runs offline" src="https://img.shields.io/badge/runs-offline-2ea44f" />
  <img alt="No network requests" src="https://img.shields.io/badge/network%20requests-none-2ea44f" />
  <img alt="No dependencies" src="https://img.shields.io/badge/dependencies-none-2ea44f" />
  <img alt="Status: first version" src="https://img.shields.io/badge/status-first%20version-d29922" />
</p>

# Campaign links

Make the links you share for an impact campaign, each tagged with where it was shared: a source, a medium and a campaign. Your website's analytics (Plausible, Matomo, Google Analytics and others) read these tags, so you can see which partner, screening host, newsletter or post sent people to your take-action page. Every link gets a QR code for printed kits, posters and slides.

Part of the [Open Filmmaker Toolkit](../../README.md). Tracking issue: [#301](https://github.com/open-filmmaker-toolkit/toolkit/issues/301).

## Contents

- [Use it](#use-it)
- [What it does](#what-it-does)
- [Saving and file conflicts](#saving-and-file-conflicts)
- [What it adds to the project file](#what-it-adds-to-the-project-file)
- [Not yet](#not-yet)
- [License](#license)

## Use it

Open `index.html` in a browser. It's one self-contained file with no installs, no accounts and no network requests.

To try it with data, click **Open file** and choose [`samples/the-river-keeps.oft.json`](../../samples/the-river-keeps.oft.json) from the top of the repo. The sample's data is made up.

## What it does

- **Tags a link.** Type the page address, then choose a source, a medium and a campaign; a term and a content tag are optional. The tagged link shows as you type, with **Copy link**.
- **Keeps the rest of the address as it was.** Parameters already in the address keep their exact spelling and order, old `utm_` tags are replaced, and the part after `#` stays at the end. An address without `https://` gets it added, and you're told.
- **Keeps the names consistent.** Values are written in lowercase with hyphens for spaces, and other symbols are removed, so `Hammond Library!` becomes `hammond-library`. You're told when a value was changed, and warned when one is close to a value already used, such as `newsleter` next to `newsletter`, with a button to use the existing one. **Check the names** lists any source, medium or campaign spelled more than one way.
- **Sources from the project.** The source list has the usual ones and the partners from the [partner CRM](../partner-crm/), the venues from [bookings](../bookings/) and the outlets from the [press list](../press-list/), or type your own.
- **Who it's for.** Each link can be for a partner, a booking, a screening, a press outlet or a social post from the [awards and social calendars](../awards-social/). Picking one suggests the source and the short name.
- **What it measures.** Each link can point to an indicator from the [theory of change](../theory-of-change/), so you know which numbers to look up for the [impact report](../impact-report/).
- **A naming rule for campaigns,** kept with the project. The usual rule is `{yyyy-mm}_{name}`, such as `2026-12_levee-comments`. A campaign that doesn't follow it gets a warning and a button to fix it, which keeps a month already in the name. Change the rule, or leave it empty to turn the check off.
- **Saved combinations.** Save a source, medium and campaign under a name, and start the next link from it.
- **Several pages at once.** Choose **Tag several pages**, paste one address a line, and each gets the same tags. Addresses that can't be tagged are pointed out.
- **A QR code for each link,** drawn in the page with no library. Download it as a PNG.
- **Warns before a shared link changes.** Changing the address or tags of a saved link gives it a new address, and anything already printed keeps the old one. You're told, with a button to save it as a new link instead.
- **In the screening kit.** The [screening kit builder](../screening-kit/) prints each host's link and QR code in their kit, from the link for that partner or booking.
- **Prints a link sheet** with each link, who it's for and its QR code.
- **CSV.** Export the links, or import them from the [spreadsheet template](../../templates/campaign-links-template.csv) or a list of tagged links from somewhere else: choose **Import from a spreadsheet**. A row's link is kept as it was shared, so its tags win over the other columns. Tags are cleaned the same way as when you type them, and rows whose address can't be read are skipped. Both are listed before anything is added.

## Saving and file conflicts

Chrome and Edge can save straight back to the file you opened. If it changed on disk since you opened it, the tool warns before saving. You can reload the latest version, save your edits as a separate copy, or explicitly overwrite the changed file. Safari and Firefox download a new copy instead.

Choose **Merge both** in that warning to combine your changes with the ones in the file instead. Chrome and Edge also remember the file you opened, so the next tool can open it with one click. To work on the file with other people, choose **Add your name**: the tools then note who has the file open and who changed each record, and **Merge two copies** combines copies made by a sync app. See [Working on a shared file](../../docs/sharing-a-project.md). Each time you save, this browser keeps a copy: **Earlier versions** shows the last few, what restoring each would undo, and restores one. See [Keeping your project safe](../../docs/backups.md).

If you close the tab without saving, the page keeps a recovery copy in this browser and offers to restore it next time.

## What it adds to the project file

A `campaignLinks` record: `convention`, the naming rule for campaigns (missing means the usual rule, empty turns the check off); `presets`, saved combinations with a `name` and any of `source`, `medium`, `campaign`, `term` and `content`; and `links`. Each link has its `url` as shared, the `base` page address, `source`, `medium`, `campaign`, `term` and `content`, a `label`, `notes`, the date it was `created`, and who it's for: one of `partnerId`, `bookingId`, `screeningId`, `pressOutletId` or `socialPostId`, plus an `indicatorId` from the theory of change.

It reads `partners`, `bookings`, `screenings`, `pressOutlets`, `socialPosts` and `theoryOfChange`. Everything else in the file is preserved. See the [data model notes](../../schemas/README.md).

## Not yet

- Counting visits or clicks. The toolkit never connects to the internet, so the numbers come from your website's analytics; type them into the [impact report](../impact-report/).
- Short links. A link shortener is an online service; paste a shortened link into the short name or the notes if you use one.

## License

GPL-3.0-or-later, like all the toolkit's code. See [Licenses](../../README.md#licenses).

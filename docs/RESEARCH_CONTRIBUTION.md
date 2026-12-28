# Research contribution

An organisation can choose to give BioCognia the corrections its members make in Plexora, to improve the algorithms that
suggest gates, contrast, regions and QC findings. It is off everywhere until that organisation's owner or administrator
accepts the terms, and then still off in every project until somebody turns it on there.

It is separate from usage reporting ([TELEMETRY.md](TELEMETRY.md)). The two share no server, database, storage, token or
staff access, and no usage reporting level turns this on or stands in for it.

## Who authorises it

Both are needed:

1. **The organisation.** An owner or administrator accepts the research contribution terms in the account portal. The
   organisation's licences then say which version was accepted.
2. **The project.** Somebody previews a contribution from one project and ticks *Allow contributions from this project*.
   This holds for that project, on that device, under that version of the terms. A copy of the project, or new terms,
   start off again.

An administrator of a computer can rule it out with the managed policy file, whatever the organisation accepted:

```json
{ "telemetry": { "contribution": false } }
```

A policy file that cannot be read rules it out too, and so does one that turns reporting off (`"max": "off"`) without
naming `contribution`. Where either the organisation or the policy does not allow it, Plexora shows nothing about it,
except the list of what a project already sent, so that it can be withdrawn.

## Sending

The card is at the end of a project's edit page. **Preview contribution** builds the file and shows its counts,
thumbnails, values and list of parts; **Save a copy** saves that same file. **Send** sends exactly the file that was
previewed. Each contribution is a separate press of Send. Nothing is sent in the background, on a schedule or when a
project is opened.

Immediately before sending, Plexora asks for the licence as it is now. If the organisation has taken its agreement back,
or the licence cannot be checked, nothing is sent.

## What is sent

One zip file, at most 25 MB:

| Part | Holds |
| --- | --- |
| `manifest.json` | versions of Plexora, of the marker knowledge base and of the terms, and the list of crops |
| `decisions.json` | for each suggestion a person accepted, changed or refused: the algorithm, the outcome, the marker's knowledge-base id, the exact threshold suggested and kept, and the time it took |
| `histograms.json` | the distribution behind each threshold in 64 fixed bins; none for a table with fewer than 200 cells |
| `crops/<random id>/` | small images around corrected results, in the marker's channel and the DNA channel, with the mask before and after where there is one |

Image crops are taken only from two-dimensional fluorescence images, and only around results that were corrected:

- at most 256 × 256 pixels each, at most 40 in a contribution and 4 for one correction;
- at least 256 pixels from every other crop, also from those of earlier contributions, so they cannot be joined;
- at most 5% of an image over all its contributions together.

Beside the file goes the licence certificate, which proves the organisation. The service keeps a keyed digest of the
organisation's id with the contribution, and no user, licence or device id.

## What is never sent

- names of files, folders, projects, datasets, samples, regions or columns, and notes;
- a marker's name as you wrote it: only the id the knowledge base has for it, otherwise `unrecognised`;
- positions in the image, pixel size, dates, and metadata of the image files;
- values of single cells, or the cell table;
- whole images, or outlines as coordinates.

## Projects that are refused

- Projects marked *Contains clinical or identifiable data*. The mark stays with the project when it is exported.
- Projects in which any name looks like a record number or a date: the project, its files and their folder, channels,
  columns, layers, regions, dataset and the labels in the cell table. The check is strict and refuses some harmless
  names. A project whose names cannot all be read is refused.
- Projects on a shared data directory.

The checks cannot recognise everything. A person's name, for instance, is not detected; it is not sent, but whether a
project may be contributed remains the decision of the person who presses Send.

Images, masks and tables on a data node are read from it. If the node is not connected, the preview says so.

## Withdrawing

Each contribution is listed in the project with **Withdraw**. The file is deleted from the service at once and is left
out of later training. The service keeps the contribution's random id, the organisation's digest, the terms version and
the dates, as a record that it was deleted. A model already trained is not changed.

Withdrawing does not depend on the terms, the policy or a current licence. The list stays on the
project's edit page as long as something in it can be withdrawn. If the project has been deleted, ask BioCognia support to delete the organisation's contributions.

A contribution has no fixed end date: it is kept until it is withdrawn. An organisation can also ask BioCognia support to
delete everything it gave, for example when it takes back its agreement, and it is deleted.

## For developers

`plexora/contribution/`: `permission.py` (the two keys and the policy), `names.py` (identifying names), `crops.py`,
`bundle.py` (the only builder; the preview is read back out of its bytes), `service.py` (the only network calls) and
`record.py` (what the project remembers). The service is `workers/contrib` in the platform repository, which checks the
same rules again before it stores anything. Tests: `tests/test_contribution.py`.

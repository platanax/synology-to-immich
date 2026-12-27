# Synology Photos albums → Immich

Recreate your **Synology Photos albums** in **Immich**, for one or several user accounts, without copying or re-uploading a single photo.

Immich can index the photo folders of a Synology NAS as an *external library*, but it only sees files and folders, not the albums you built by hand in Synology Photos. These scripts read the albums from the Synology Photos database and rebuild them in Immich, using the files Immich has already indexed.

> **Warning:** this relies on the internal PostgreSQL database of Synology Photos (`synofoto`), which Synology does not document and may change between versions. The export is read-only, but check the results on a single album before running everything.

## Contents

| File | Role |
|---|---|
| `export_synology.sh` | Runs on the NAS. Exports the albums to a JSON file (read-only). |
| `export_synology.sql` | The same query as plain SQL, if you prefer to run it yourself. |
| `synology_vers_immich_albums.py` | Reads the export and creates the albums in Immich through its API. |
| `espaces.exemple.json` | Example settings file, to copy to `espaces.json` and adapt. |

## How it works

1. **Export.** The query lists, for every normal album: the album, its Synology owner, and each photo with the *space* it lives in (a user's personal space, or the shared space), its folder and its file name.
2. **Matching.** For each photo, the script builds the path as seen by the Immich container:
   `<container folder of the space> + <Synology folder> + / + <file name>`
   and looks this path up in the files indexed by Immich (`originalPath`). Matching by path avoids confusing two photos that share a name, and works whatever the file format.
3. **Creation.** The album is created in the Immich account of its owner (or reused if it already exists) and the matching photos are added to it.
4. **Sharing.** Immich only lets an account add photos it can access. If an album contains photos indexed under another Immich account (typically the shared space, indexed by a single account), that account is added to the album as an **editor** and adds its own photos. Run the script in simulation mode to see which albums will be shared.

The script is **idempotent**: albums with the same name for the same owner are reused, and photos already in an album are not duplicated, so it can be run again (for instance after a library scan finishes).

By default it only **simulates**. Nothing is created without `--apply`.

## Prerequisites

- A Synology NAS with **Synology Photos** and **SSH** enabled (Control Panel → Terminal & SNMP), and an administrator account.
- A running **Immich** instance with one Immich account per Synology user whose albums you want to migrate.
- **The Synology photo folders must already be mounted in Immich as external libraries, for each user.** This is mandatory: the scripts do not import any photo, they only add to albums the files that Immich has already indexed. Concretely, for each Synology user (and for the shared space, if you use it):
  1. mount the photo folder (usually `/volume1/homes/<user>/Photos`, and `/volume1/photo` for the shared space) in the `immich-server` container, **read-only**;
  2. declare it as an **external library** owned by the matching Immich user;
  3. **run the scan and wait until it is finished** (Administration → Job Queues).

  Photos that are not indexed yet cannot be added to albums.
- Python 3.8+ on the machine running the migration script (standard library only, nothing to install).

### Example of Immich mounts

In the `volumes:` section of the `immich-server` service:

```yaml
    volumes:
      - ${UPLOAD_LOCATION}:/data
      - /volume1/homes/alice/Photos:/mnt/photos-alice:ro   # Immich user: alice
      - /volume1/homes/bob/Photos:/mnt/photos-bob:ro       # Immich user: bob
      - /volume1/photo:/mnt/photos-shared:ro               # Immich user: alice
```

Then, in Immich (**Administration → External Libraries**), create for each Immich user a library whose import path is the container folder (`/mnt/photos-alice`, etc.) and run a scan. Wait until the scan jobs are finished before migrating.

Tip: on a Synology, add the exclusion pattern `**/@eaDir/**` to each library to avoid indexing the NAS's technical files.

## Step-by-step procedure

### 1. Describe your spaces

Copy the example file and adapt it:

```bash
cp espaces.exemple.json espaces.json
```

```json
{
  "espaces": {
    "alice": { "compte_immich": "alice", "dossier": "/mnt/photos-alice" },
    "bob":   { "compte_immich": "bob",   "dossier": "/mnt/photos-bob" },
    "/volume1/photo": { "compte_immich": "alice", "dossier": "/mnt/photos-shared" }
  }
}
```

- Each key is a Synology **space**: a DSM user name (case-sensitive, exactly as in Synology Photos), or the folder of the shared space.
- `compte_immich` is the Immich account whose external library indexes this space.
- `dossier` is the path of this space **as seen inside the Immich container**.

Keep `espaces.json` private: it contains your user names.

### 2. Export the albums from the NAS

Copy `export_synology.sh` to the NAS, then, over SSH with an administrator account:

```bash
chmod +x export_synology.sh
./export_synology.sh                 # writes ./albums_synology.json
```

The script asks for your `sudo` password, queries the database in read-only mode, writes the file readable by you only, and prints the number of albums per owner. If the database is not called `synofoto` on your system, run `SYNOFOTO_DB=name ./export_synology.sh`.

Copy `albums_synology.json` next to the migration script. It contains the names of all your photos: keep it private and delete it once the migration is done.

### 3. Create an API key in each Immich account

In Immich: **Account settings → API Keys**. Give each key these permissions:

`asset.read`, `album.read`, `album.create`, `albumAsset.create`, `albumUser.create`, `user.read`

The script asks for the keys when it starts, without echoing them, and never writes them to disk. It first prints which accounts it needs; press **Enter** instead of a key to skip an account (its photos are then skipped and reported).

### 4. Simulate

```bash
python3 synology_vers_immich_albums.py albums_synology.json --immich http://IMMICH_IP:2283
```

For each album it prints `account / album: found/total`, and which accounts the album will be shared with. Check that the counts are what you expect. Photos that could not be matched are listed in `photos_non_associees.txt`.

### 5. Create the albums

Try a single album first:

```bash
python3 synology_vers_immich_albums.py albums_synology.json --immich http://IMMICH_IP:2283 --album "Holidays 2024" --apply
```

Then run everything:

```bash
python3 synology_vers_immich_albums.py albums_synology.json --immich http://IMMICH_IP:2283 --apply
```

## Options

| Option | Meaning |
|---|---|
| `export` | JSON file produced by `export_synology.sh` (required). |
| `--immich URL` | Base URL of the Immich server (required). |
| `--config FILE` | Settings file (default: `espaces.json`). |
| `--album NAME` | Only process albums with this name. |
| `--apply` | Actually create albums. Without it, simulation only. |

## Limitations

- Only **normal albums** are migrated. Synology "condition" albums (filled automatically by criteria: people, places, dates…) are not.
- Album covers, descriptions, sort order and the original sharing settings of Synology are not reproduced.
- An album must have the same name in Immich to be reused; two albums with the same name and the same owner are merged.
- Photos that Immich has not indexed (scan unfinished, excluded files) cannot be matched. Run the script again after the scan.
- Sharing with another account makes the album visible to that account. If an album contains photos from the shared space, the account that indexes the shared space is added as editor.

## Troubleshooting

- **Everything is "not found"**: the container path in `espaces.json` does not match the Immich mount, or the Synology folder has a different case. Compare with a file's path shown in Immich.
- **Some photos missing**: the library scan is still running, or the files are in a space not listed in `espaces.json` (they are reported as "unknown space").
- **`HTTP 401/403` error**: wrong API key, or missing permission.
- **Unknown owner**: the Synology user name in the export is not a key of `espaces.json` (check the exact spelling).
- **Accents in file names**: paths are compared in Unicode NFC form, so macOS-style names are handled.

## Security and privacy

- The export is read-only (`default_transaction_read_only`), and the Immich mounts should be read-only too (`:ro`).
- The API keys are only kept in memory for the duration of the run.
- Do not publish `espaces.json`, the export, or `photos_non_associees.txt`: they contain user names and file names.

## Disclaimer

This is an independent tool, not affiliated with Synology or Immich. It depends on an undocumented database schema and on the Immich API at the time of writing. Use it at your own risk, and keep a backup of your photos and of your Immich database.

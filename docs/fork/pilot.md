# Pilot checklist

For trying an unofficial build on one machine that runs the official 2.4.4.
The data format is the same, so you can go back at any time. Do not put names of
machines or customers in this file: it is public.

## Before you start

- [ ] Read `NOTES.md`. If the machine uses TLS, check the key sizes listed there.
      The Debian package and the container image use Debian's OpenSSL, so the
      stricter limits only apply to Linux builds that bundle OpenSSL.
- [ ] Compare the file with `SHA256SUMS`: `sha256sum -c SHA256SUMS --ignore-missing`,
      or `Get-FileHash FILE` on Windows. The Windows files are not signed, so
      Windows may show a warning.
- [ ] Note the current state: `rethinkdb --version`, and the number of rows in each
      table. In the Data Explorer of the admin page:

      r.db('DATABASE').tableList().map(function (t) {
        return {table: t, rows: r.db('DATABASE').table(t).count()};
      })

- [ ] Debian: download the official package for going back, and keep it on the machine:
      https://download.rethinkdb.com/repository/debian-bookworm/pool/r/rethinkdb/rethinkdb_2.4.4~0bookworm_amd64.deb
- [ ] Container: make sure the old image stays on the machine (`docker image ls`), and
      do not run `docker image prune -a` during the pilot.
- [ ] Optional: `rethinkdb dump`. It needs the Python driver on the computer where you
      run it. The copy in the next section is the backup you need for going back.

## Install

Stop the HMI first, then the database. **Copy the data directory only while the
database is stopped.**

### Windows

- [ ] Stop RethinkDB and copy the data directory (`rethinkdb_data`, or the one after
      `--directory`) to another disk.
- [ ] Keep the old `rethinkdb.exe` under another name.
- [ ] Unpack the zip, put the new `rethinkdb.exe` in the old one's place, and start it
      the same way as before.

### Debian 12

- [ ] Find the data directory: `grep -H '^ *directory' /etc/rethinkdb/instances.d/*.conf`.
      Without such a line it is `/var/lib/rethinkdb/INSTANCE/data`.
- [ ] `sudo /etc/init.d/rethinkdb stop`, then
      `sudo cp -a DATA_DIRECTORY DATA_DIRECTORY.before`
- [ ] The copy has a file `metadata` and one file for each table:
      `sudo ls -l DATA_DIRECTORY.before`
- [ ] `sudo apt-get install ./rethinkdb-VERSION-debian12-amd64.deb`. This starts the
      database again.
- [ ] `sudo apt-mark hold rethinkdb`, so that an automatic update does not replace it.

### Container

- [ ] `docker compose stop rethinkdb`, then copy what the container has in `/data`.
      This uses the container itself, because Docker makes an empty volume without a
      warning if you mistype a volume's name:

      docker run --rm --volumes-from "$(docker compose ps -aq rethinkdb)" \
        -v "$PWD:/to" debian:bookworm-slim tar czf /to/rethinkdb-before.tar.gz -C /data .

- [ ] The copy contains the database. This must print a line that ends in `metadata`:

      tar tzf rethinkdb-before.tar.gz | grep metadata

- [ ] `docker load -i rethinkdb-VERSION-image-linux-amd64.tar.gz`
- [ ] Set `image: rethinkdb-unofficial:VERSION` in the compose file. Nothing else
      changes. Then `docker compose up -d rethinkdb`.

## Check

- [ ] `rethinkdb --version` shows the new version. So does the server itself:
      `r.db('rethinkdb').table('server_status')('process')('version')`
- [ ] The row counts are the same as before.
- [ ] The HMI connects, and a change made on one screen appears on another.
- [ ] Restart the database while the HMI runs. The HMI connects again and shows
      current values.
- [ ] Pull the plug once while the machine writes data. Do this only on a machine
      where it is safe. Afterwards the database starts and the last values are there.

## Watch for two weeks

- [ ] Once a day: does the database run, and is its memory use steady?
- [ ] Once a day: new errors in the log? It is `log_file` in the data directory.
- [ ] At the end: compare the row counts with what you expect.

## Go back

No conversion is needed, and everything written in the meantime stays.

- Windows: stop RethinkDB, put the old `rethinkdb.exe` back, and start it.
- Debian: `sudo apt-mark unhold rethinkdb`, then
  `sudo apt-get install --allow-downgrades ./rethinkdb_2.4.4~0bookworm_amd64.deb`
- Container: set the old image again, then `docker compose up -d rethinkdb`.

Use the copy of the data directory only if the data itself is damaged: you lose
everything written since the copy.

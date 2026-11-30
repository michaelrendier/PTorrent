# The Julius Caesar corpus

A set of `.ptorrent` files, one per author, with explicit download links. It is the starting vocabulary and style for a chat model that begins as Julius Caesar.

## What is in it

| File | Author | Links | Weight | Content |
|------|--------|------:|:------:|---------|
| `caesar.ptorrent` | Julius Caesar | 9 | **3.0** | *Gallic War* and *Civil War*, Latin then English. Also the African, Alexandrian and Spanish war narratives, tagged `CAESAR_DISPUTED` |
| `cicero.ptorrent` | Cicero | 104 | **2.0** | 59 works and the *Commentariolum Petitionis* (disputed): speeches, rhetoric, philosophy and the four letter collections |
| `cato.ptorrent` | Cato the Elder | 24 | **2.0** | *De Agri Cultura*: Latin then English, section by section (A to L) |
| `plutarch.ptorrent` | Plutarch | 24 | 1.0 | Greek then English: Lives of Caesar, Pompey, Crassus, Cato the Younger, Cicero, Brutus, Antony, Lucullus, Sertorius, Marius, Sulla and Marcus Cato |
| `appian.ptorrent` | Appian | 2 | 1.0 | *Civil Wars*, Greek then English |
| `dio.ptorrent` | Cassius Dio | 12 | 1.0 | *Roman History* books 36 to 47, English only |
| `suetonius.ptorrent` | Suetonius | 24 | 1.0 | the twelve Lives, Latin then English |
| `sallust.ptorrent` | Sallust | 4 | 1.0 | *Catiline*, *Jugurtha* |
| `livy.ptorrent` | Livy | 2 | 1.0 | *Ab urbe condita* (the books that survive) |
| `lucan.ptorrent` | Lucan | 2 | 1.0 | *Pharsalia* |
| `florus.ptorrent` | Florus | 1 | 1.0 | *Epitome* (Latin only) |
| `nepos.ptorrent` | Cornelius Nepos | 25 | 1.0 | 25 Lives (Latin only) |
| `valerius_maximus.ptorrent` | Valerius Maximus | 1 | 1.0 | *Memorable Deeds and Sayings* (Latin only) |

234 links in all. Fragments are left out. Caesar's own words quoted inside other people's books are a later step.

## The weights

Cody gave the order: Caesar first, then Cicero and Cato (who were with him nearly every day), then everyone else. **The numbers 3.0, 2.0 and 1.0 are assigned by me, not derived**; they are a placeholder. Change them in one place: `WEIGHT` in `sources.py`. In each file, `primary_tags` names the author's own tag and `primary_weight` is that weight; disputed works carry a different tag (`CAESAR_DISPUTED`), so they get the ordinary context weight of 1.0.

## Where the links point

* **Latin and Greek texts:** the Perseus Digital Library's GitHub repositories (`canonical-latinLit` at commit `73723c2`, `canonical-greekLit` at commit `6d7829c`). Every link names a commit, so it never changes. A link exists only because the repository listing at that commit contains the file.
* **Cato's *De Agri Cultura* and Dio's English:** LacusCurtius (Bill Thayer, University of Chicago). The links come from the site's own tables of contents.
* One Latin or Greek edition and one English edition per work: the lowest-numbered of each. The other editions are named in `manifest.json`, not linked.
* In each file, a work's Latin or Greek comes first and its English follows, so the two sit side by side in the artifact.

## Licences, plainly

* Perseus texts: CC BY-SA 4.0. 104 of the 172 Latin file headers say so themselves; the other 68 say nothing, so the repository's own statement applies ("unless otherwise indicated"). `manifest.json` records which basis holds for each file. Credit to Perseus travels with each text in its header.
* The English translators named in the headers include public-domain ones (Perrin for Plutarch, Horace White for Appian, McDevitte and Bohn for the *Gallic War*).
* Thayer's pages: the site states that the text and translation are in the public domain. That is the site's own statement, copied into the manifest, not checked independently. Treat them as local use.
* CC BY-SA asks for attribution and share-alike when a work is redistributed or adapted. Whether training a model counts as adapting is not settled. Local use is fine; get advice before releasing a model.

## Gaps

English is missing in Perseus for the *Bellum Hispaniense*, 16 of Cicero's works (the rhetorical and philosophical ones), Florus, Valerius Maximus and all of Nepos. Dio's Greek is not available as a full text. *De Legibus* is not in the repository. Velleius Paterculus, Eutropius, Orosius and Varro are not in the Perseus Latin repository at all. Cody will machine-translate where needed; public-domain translations can be added later with their licences checked.

## Run it

From the repository root, with the repository's `.venv`. Every request uses a Mozilla user agent and waits 5 seconds per host.

```sh
.venv/bin/python -m aggregators.caesar_corpus.build plan        # list the repositories at the pinned commits and choose the editions
.venv/bin/python -m aggregators.caesar_corpus.build facts --latin-tarball PATH   # title, translator and licence of every file
.venv/bin/python -m aggregators.caesar_corpus.build assemble    # write out/*.ptorrent and out/manifest.json (the core's parser checks each file)
.venv/bin/python -m aggregators.caesar_corpus.build verify --then-submit --start   # check every link answers, then add and start the jobs on the web API
.venv/bin/python -m aggregators.caesar_corpus.build status
```

Everything is written under `~/.local/share/ptorrent/caesar_corpus/` (`CC_DATA` changes it); the files to use are in its `out/` folder.

## What the crawler stores

For each link the crawler removes the XML tags and keeps the text. The Perseus header (title, editor, translator, licence line) stays at the top of each text, which keeps the attribution with it.

## Tests

```sh
.venv/bin/python -m pytest aggregators/caesar_corpus/tests -q     # offline; no network
```

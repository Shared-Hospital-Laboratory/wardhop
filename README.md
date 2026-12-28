# wardhop

Visualise patient movements across wards and time for IPAC (infection
prevention and control) investigations, and work out who was where with whom.

![Timeline of eleven patients' ward stays over four weeks: one lane per patient, bars coloured by ward and labelled with the room number, stars marking specimens coloured by genome cluster, black crosses marking specimens that were not sequenced, and shaded vertical bands marking contact windows.](example/timeline.png)

Given a line list of ward stays, `wardhop` produces the figure above and three
tables:

- an interactive **timeline**: one lane per patient, one bar per stay,
  coloured by ward so transfers are obvious, specimen collection dates marked
  and contact windows shaded. Where sequencing results are in the extract, the
  specimen marker is starred and coloured by genome cluster, so a genomic link
  can be read against the ward bars underneath it;
- an interactive **contact timeline**: the overlaps only, coloured by pair;
- **`_contacts.csv`**: one row per patient pair, with hours shared;
- **`_clusters.csv`**: patients linked transitively through shared contacts,
  which is how a chain across two wards becomes visible.

## Install

```bash
pip install -e .            # add [dev] for pytest
```

The distribution is `ward-hop`; the import package is `wardhop`, since a hyphen
is not legal in a Python identifier. The console script is `wardhop`.

## Example

`example/demo_stays.xlsx` is a small fabricated extract for trying the tool out:

```bash
wardhop -i example/demo_stays.xlsx -o example/output/case
```

```
13 stays | 11 patients | 8 direct and 1 indirect contact windows

Contacts by pair (hours shared, longest first)
          label_a         label_b contact_type  overlap_hours  n_windows                       locations
   BROWN [100002]   CHEN [100003]       direct          193.0          2  General Hospital | 3East | 301
ANDERSON [100001]  BROWN [100002]       direct          141.0          1  General Hospital | 5West | 512
 HUSSEIN [100008] IVANOV [100009]       direct          140.0          1 Riverside Health | 2North | 210
    CHEN [100003] GARCIA [100007]       direct           73.0          1  General Hospital | 3East | 301
   BROWN [100002]  EVANS [100005]       direct           47.0          1  General Hospital | 5West | 512
ANDERSON [100001]   DIAZ [100004]       direct            6.0          1  General Hospital | 5West | 512
   BROWN [100002]   DIAZ [100004]       direct            6.0          1  General Hospital | 5West | 512
ANDERSON [100001]  EVANS [100005]     indirect            0.0          1  General Hospital | 5West | 512

Contact clusters (transitive; patients linked through shared contacts)
 cluster_id  cluster_size     patient_label  n_contacts
          1             6 ANDERSON [100001]           3
          1             6    BROWN [100002]           4
          ...
          2             2  HUSSEIN [100008]           1
          2             2   IVANOV [100009]           1
```

### What the example extract contains

13 stay rows for 11 patients, each row placed to exercise one behaviour. The
test suite asserts exactly the result above, so the file doubles as the
regression fixture.

| Feature | Rows involved |
|---|---|
| Transmission chain across two wards | ANDERSON → BROWN (bay 512, 5West) → CHEN (room 301, 3East). ANDERSON and CHEN never shared a room, so only the cluster links them. |
| Short overlap | DIAZ shares 512 with ANDERSON and BROWN for **6 hours** |
| Back-to-back turnover | EVANS enters 512 the minute ANDERSON leaves (0-hour gap) |
| Repeated room numbers | FOSTER is in room **512 on 3East** while others are in **512 on 5West** |
| Patient still admitted | GARCIA has a blank discharge |
| Split admission | BROWN's 3East stay is two contiguous ADT rows |
| Second, unrelated cluster | HUSSEIN and IVANOV at another site |
| Sampled but unconnected | JOHNSON, KOWALSKI |

### Genome clusters in the example

Sequencing is what turns a ward contact into a transmission hypothesis, so the
extract carries a `Genome Cluster` per specimen. Three of the eleven are blank:
a real line list always runs ahead of the sequencing queue.

| Genome cluster | Patients | What it shows |
|---|---|---|
| `MRSA-A` | ANDERSON, BROWN, CHEN, GARCIA | The chain, corroborated. All four sit in contact cluster 1, linked through shared rooms, and all four carry the same genome: the epidemiology and the sequencing point the same way. |
| `MRSA-A` | FOSTER | Same genome, **no shared room**. FOSTER is in 512 on 3East while the chain is in 512 on 5West; grouping on room number alone would have produced a contact that looks like the explanation and is not one. |
| `MRSA-B` | EVANS | The opposite error: 47 hours in bay 512 with BROWN, and a different genome. Contact is not transmission. |
| `MRSA-C` | HUSSEIN, IVANOV | The second cluster at the other site, genomically distinct. |
| *(blank)* | DIAZ, JOHNSON, KOWALSKI | Isolate not sequenced; the specimen still plots, as a black cross. |

`example/timeline.png` above is a static export of the `_timeline.html` this
command writes; `python example/render_png.py` regenerates it, so the README
cannot drift from the tool's actual output. That export needs `kaleido`, which
is deliberately not a dependency — wardhop itself only ever writes HTML.

## Use on real data

```bash
wardhop -i line_list.xlsx -o investigation/case
```

| Option | Why |
|---|---|
| `--buffer 12h` | Count a patient admitted within 12 h of the previous occupant leaving as an **indirect** contact. Set it to the organism's environmental persistence. Default `0h` = exact turnover only. |
| `--min-overlap 1h` | Drop incidental overlaps shorter than this. |
| `--sheet NAME` | Worksheet name or index. |

### Input schema

Headers are matched case- and punctuation-insensitively, so the usual variants
are accepted (`In` / `Admit` / `Room In`, `MRN` / `Medical Record Number`,
`Location, Unit (if known)` / `Ward`, and so on).

**Required:** `Room`, `In`, `Out`, and at least one of `MRN`,
`Patient Last Name`, `Sample Accession`.
**Optional but recommended:** `Location, Site`, `Location, Unit (if known)`,
`Sample Collection Date`, `Sample Accession`, `Genome Cluster` (also accepted as
`WGS Cluster`, `SNP Cluster`, `SNP Address`).

`Out` may be blank for a patient still admitted; the stay is censored at the
latest date in the extract rather than dropped.

## Note on patient data

Extracts and output files contain identifiable patient data. The figures are
self-contained HTML with the line list embedded, so treat them as you would the
spreadsheet.

## Tests

```bash
pytest
```

76 tests, run against `example/demo_stays.xlsx`; each names the failure mode it
guards against.

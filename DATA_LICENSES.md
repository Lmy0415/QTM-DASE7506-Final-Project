# Data sources and third-party notices

All CSV inputs are public, versioned releases. The Git blob identities were checked on the full downloaded bytes. The USDA ZIP archives passed CRC validation and have local SHA-256 digests for both the archives and the selected CSV members.

| File | Source rows | SHA-256 | Download |
|---|---:|---|---|
| airports.csv | 86475 | `6daf3cc78c5406332644d1240664c9dc61102306640e2fcffbe553b66f892407` | [source](https://raw.githubusercontent.com/davidmegginson/ourairports-data/a61474221b74d1acec6871f8fd18303127723c98/airports.csv) |
| regions.csv | 3987 | `9220d6582b804cfdec8432e5bb21456699c9df8969bf5d8886beb62ff0b1318b` | [source](https://raw.githubusercontent.com/davidmegginson/ourairports-data/a61474221b74d1acec6871f8fd18303127723c98/regions.csv) |
| runways.csv | 49938 | `9ec61321da5d22087b026dcc0ac4fb9f77109d27a436893eabe609fa7f46c56d` | [source](https://raw.githubusercontent.com/davidmegginson/ourairports-data/a61474221b74d1acec6871f8fd18303127723c98/runways.csv) |
| teams.csv | 3614 | `9d1c390df5d2a422175f6bcfb56d099cfb9c5805586ba5e3f8c895a9952423ad` | [source](https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/1dcc2bf5f955cc1224a3e1307256e1fe86b68dae/csv/Lahman/Teams.csv) |
| franchises.csv | 203 | `bf95675d4deffe20e405519991edb8543dccb4507c99b5fe598e987ef3aa8025` | [source](https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/1dcc2bf5f955cc1224a3e1307256e1fe86b68dae/csv/Lahman/TeamsFranchises.csv) |
| batting.csv | 128598 | `a4083e2d4bacf411c352686fd7c0696eaa4bc8719b718db5e9c45ac90fd95b35` | [source](https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/1dcc2bf5f955cc1224a3e1307256e1fe86b68dae/csv/Lahman/Batting.csv) |
| sr_legacy.zip | ZIP | `b80817294b8850530aaedf2e515c02593b1824f763a0ff356e5c2081643e6fd0` | [source](https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_sr_legacy_food_csv_2018-04.zip) |
| support_2019.zip | ZIP | `67c9abfdd8634fcec058c78154c31627c3c6b21e42ddd9d8cb2dc0805ae3d8de` | [source](https://fdc.nal.usda.gov/fdc-datasets/FoodData_Central_Supporting_Data_csv_%202019-04-02.zip) |

OurAirports provides the airport, region and runway data in the public domain. The build pins commit a61474221b74d1acec6871f8fd18303127723c98 and uses the complete airport file. Numeric airport IDs link runways to facilities. [OurAirports downloads and terms](https://ourairports.com/data/) · [Field dictionary](https://ourairports.com/help/data-dictionary.html)

Sean Lahman and the Society for American Baseball Research compiled the baseball records. The study uses the Lahman CSV release from Rdatasets commit 1dcc2bf5f955cc1224a3e1307256e1fe86b68dae. The data and adapted baseball observations carry CC BY-SA 3.0 attribution and share-alike terms. Source row identifiers, player IDs and the year/league/team composite are preserved where needed. [SABR](https://sabr.org/lahman-database/) · [R package](https://cdalzell.github.io/Lahman/) · [License](https://creativecommons.org/licenses/by-sa/3.0/)

U.S. Department of Agriculture, Agricultural Research Service. FoodData Central, SR Legacy, April 2018 release. Accessed December 4, 2026. CC0 1.0. This archive already contains the nutrient and category dimensions, so the 2019 supporting archive serves as a recorded download only. [Download listing](https://fdc.nal.usda.gov/download-datasets/) · [USDA attribution](https://fdc.nal.usda.gov/)

The private research archive retains the raw files. This course repository also distributes task snapshots, summary text, response projections and derived evidence counts. The baseball snapshots select and reformat source rows and add clearly identified synthetic task revisions. The Lahman-derived snapshots and associated adaptations are distributed under CC BY-SA 3.0, with attribution to Sean Lahman and SABR. Synthetic revision overlays identify conflicts in the reconciliation tasks.

The proxy tokenizer uses OpenAI Whisper’s GPT-2 token ranks. The original MIT copyright and permission notice accompanies the asset. [WHISPER_LICENSE.txt](src/data/WHISPER_LICENSE.txt)

The paper source retains its IEEEtran class and bibliography style notices. Those files specify their own terms. No new license is assigned to the research code or the manuscript by this packaging step.

The database copyright notice credits SABR and Sean Lahman. The R package software itself has separate terms and is not redistributed here. [Database release notice](https://github.com/myceliumdata/lahman-seed/blob/main/lahman_1871-2025_csv/readme2025.txt) · [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)

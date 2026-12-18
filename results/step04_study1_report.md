# Study 1 statistics

## Input paths

- dataset revision f12f35c1a0a6084770f68fa40a6167d36b1984e1
- main sample and flag audit: /agent/repos/lost-across-languages/data/interim/study1_labelling.xlsx
- second rater: PENDING. Searched /agent/repos/lost-across-languages/data/interim/study1_second_rater.xlsx, /agent/repos/lost-across-languages/data/interim/study1_rater2.xlsx, /agent/repos/lost-across-languages/data/labels/study1_second_rater.xlsx, /agent/repos/lost-across-languages/data/labels/study1_rater2.xlsx

## Main sample

| quantity | value |
| --- | --- |
| KEEP = yes | 222 / 300 |
| share | 0.740000 |
| Wilson 95% CI | 0.687552 to 0.786379 |
| Wilson FPC 95% CI | 0.700589 to 0.775883 |
| estimated count in pool of 710 | 525.400000 |
| estimated count, Wilson 95% | 488.161904 to 558.329372 |
| estimated count, FPC 95% | 497.417899 to 550.877099 |

### EXCLUDE_REASON

| reason | count |
| --- | --- |
| code_or_log | 23 |
| finglish_only | 4 |
| no_real_switch | 27 |
| not_persian | 3 |
| pasted_text | 13 |
| translation_or_rewrite | 8 |

### Among KEEP = yes

#### SWITCH_TYPE

| value | count | percent |
| --- | --- | --- |
| between_turns | 76 | 34.234234 |
| both | 23 | 10.360360 |
| intra_sentential | 123 | 55.405405 |

#### DIRECTION

| value | count | percent |
| --- | --- | --- |
| both | 18 | 8.108108 |
| en_to_fa | 52 | 23.423423 |
| fa_to_en | 29 | 13.063063 |
| mixed_only | 123 | 55.405405 |

#### FINGLISH

| value | count | percent |
| --- | --- | --- |
| no | 221 | 99.549550 |
| yes | 1 | 0.450450 |

#### INSERTED, in-sentence mixing only

n = 146

| value | count | percent |
| --- | --- | --- |
| mixed | 1 | 0.684932 |
| named_entity | 43 | 29.452055 |
| other | 5 | 3.424658 |
| quoted_content | 22 | 15.068493 |
| technical_term | 70 | 47.945205 |
| whole_clause | 5 | 3.424658 |

## C2 switch turn

### KEEP = yes, between-turn switch

| quantity | value |
| --- | --- |
| n | 99 |
| median | 2 |
| Q1 | 2.000000 |
| Q3 | 3.000000 |
| IQR | 1.000000 |
| C2 |  |
| reason | The median is not a whole number from 3 to 5. No C2 value was chosen. |

| FIRST_SWITCH_TURN | count |
| --- | --- |
| 2 | 55 |
| 3 | 23 |
| 4 | 9 |
| 5 | 6 |
| 6 | 1 |
| 7 | 1 |
| 8 | 2 |
| 12 | 1 |
| 13 | 1 |

### KEEP = yes, between-turn switch, 6 or more user turns

| quantity | value |
| --- | --- |
| n | 32 |
| median | 3.000000 |
| Q1 | 2.000000 |
| Q3 | 5.000000 |
| IQR | 3.000000 |

| FIRST_SWITCH_TURN | count |
| --- | --- |
| 2 | 9 |
| 3 | 10 |
| 4 | 3 |
| 5 | 4 |
| 6 | 1 |
| 7 | 1 |
| 8 | 2 |
| 12 | 1 |
| 13 | 1 |

The median is not a whole number from 3 to 5. No C2 value was chosen. Please choose the C2 turn.

## Reliability

PENDING. The second rater file is missing, so kappa was not estimated.

## Flag audit precision

A row confirms a filter when KEEP = no and EXCLUDE_REASON matches that filter.

| flag | confirmed | n | precision | Wilson 95% CI |
| --- | --- | --- | --- | --- |
| flag_translation | 11 | 23 | 0.478261 | 0.292372 to 0.670373 |
| flag_not_persian | 13 | 16 | 0.812500 | 0.569911 to 0.934084 |
| flag_finglish | 5 | 8 | 0.625000 | 0.305742 to 0.863156 |
| flag_pasted | 0 | 13 | 0.000000 | 0.000000 to 0.228095 |
| flag_code_removed | 1 | 2 | 0.500000 | 0.094531 to 0.905469 |
| flag_log_or_code_inline | 1 | 8 | 0.125000 | 0.022417 to 0.470888 |

# 10. Data licences and redistribution status (statewide 2.0 raw sources)

Status of the nine raw sources listed in `data/statewide/raw/manifest.json`. Checked on 2026-12-19 against the publisher sites. This document records what was found. It is not legal advice, and it does not grant any licence.

## Status values

- **permitted**: the publisher states an open or unrestricted reuse licence.
- **permitted with attribution**: the publisher states reuse is allowed if the source is credited.
- **non-commercial only**: reuse is limited to non-commercial use.
- **no redistribution**: the publisher prohibits reproduction or redistribution.
- **UNKNOWN**: no terms were found, or the stated terms require permission that has not been granted. Treated as blocking for public distribution.

## Summary table

| Source id | Publisher | URL checked | Licence or terms text (quoted) | Redistribution status | Date checked | Project may do |
|---|---|---|---|---|---|---|
| `cmchis_nk48_csv` (`nk48-hospitals-2026-12-19.csv`) | Chief Minister's Comprehensive Health Insurance Scheme (CMCHIS), Tamil Nadu | https://www.cmchistn.com/nk-48/hospitals | No terms, copyright or licence text found. The fetched page contained only the title "Chief Minister's Comprehensive Health Insurance Scheme". Site footer and policy pages not retrievable. | UNKNOWN | 2026-12-19 | Internal prototype use only. No public distribution of the CSV or derived rows. |
| `cmchis_speciality_csv` (`speciality-wise-hospitals-2026-12-19.csv`) | CMCHIS | https://www.cmchistn.com/empanelment/speciality-wise-hospital-list | No terms, copyright or licence text found on the page (title only in the fetch). | UNKNOWN | 2026-12-19 | Internal prototype use only. No public distribution. |
| `cmchis_empanelment_csv` (`tpa-hospitals-2026-12-19.csv`) | CMCHIS | https://cmchistn.com/empanelment (also checked https://www.cmchistn.com/ , /terms-and-conditions, /copyright-policy: no terms found) | No terms, copyright or licence text found. Fetched pages contained only the title. | UNKNOWN | 2026-12-19 | Internal prototype use only. No public distribution. |
| `mohfw_ce_part1` (`tamil page1 data_with date.pdf`) | Ministry of Health and Family Welfare (MoHFW), Clinical Establishments registry | https://clinicalestablishments.mohfw.gov.in/en/copyright-policy | "Material featured on this Portal may be reproduced free of charge after taking proper permission by sending a mail to us." Also: "the material has to be reproduced accurately and not to be used in a derogatory manner or in a misleading context"; "the source must be prominently acknowledged"; "the permission to reproduce this material shall not extend to any material which is identified as being copyright of a third party." | UNKNOWN (reuse requires prior written permission from MoHFW; none on file) | 2026-12-19 | Internal prototype use only. Do not publish. Obtain written permission before any public release. |
| `mohfw_ce_part2` (`tamil page2_with_date.pdf`) | MoHFW, Clinical Establishments registry | as above | as above | UNKNOWN | 2026-12-19 | as above |
| `mohfw_ce_part3` (`tamil page3_with_date.pdf`) | MoHFW, Clinical Establishments registry | as above | as above | UNKNOWN | 2026-12-19 | as above |
| `mohfw_ce_part4` (`tamil page4_with_date.pdf`) | MoHFW, Clinical Establishments registry | as above | as above | UNKNOWN | 2026-12-19 | as above |
| `mohfw_ce_part5` (`tamil page5_with_date.pdf`) | MoHFW, Clinical Establishments registry | as above | as above | UNKNOWN | 2026-12-19 | as above |
| `mohfw_ce_part6` (`tamil page6_with_date.pdf`) | MoHFW, Clinical Establishments registry | as above | as above | UNKNOWN | 2026-12-19 | as above |

Notes on the table:

- The MoHFW portal's copyright text is the only explicit terms text found for the registry PDFs. It makes reuse conditional on prior permission. Because no permission is on file, the status is UNKNOWN, not permitted.
- The "Terms & Condition" page linked from the MoHFW footer (https://clinicalestablishments.mohfw.gov.in/en/term-conditions) was not retrievable in the check. Its text is not reflected here.
- Other MoHFW sites carry stricter notices, for example the Clinical Establishments blood centre standards PDF ("no part of it may be reproduced ... without permission"). Those do not apply to the registry PDFs, but they show that per-document notices must be checked.
- The PDFs themselves were not inspected for embedded copyright notices in this check. That is an open item.
- CMCHIS pages returned only a title in every fetch, so the CMCHIS status is UNKNOWN because no terms could be read, not because terms were found to be restrictive.

## Personal contact fields in the registry PDFs

The registry PDFs contain personal contact fields, including email addresses and 10-digit mobile numbers.

- These fields must not be published in any form. Not in the public JSON, CSV, SQLite or quality report, and not in screenshots or demos shared outside the team.
- The public release excludes them. `data_v2/pdf_registry.py` reads the email column and mobile numbers only to drop them. `data_v2/release.py` writes the release outputs only after the contact-pattern check (`contact_hits` and `db_contact_hits` in `data_v2/release_validation.py`) passes, and raises an error if an email or 10-digit number appears in any output.
- Contact values that the PDF merges into free text are removed by `scrub_contact_numbers`. The check is pattern-based, so it is a backstop and not a guarantee. Do not rely on it alone when handling the raw PDFs.
- Internal copies of the raw PDFs still contain these fields. Keep them within the team and do not attach them to tickets, PRs or public issues.

## Consequence for the release

Public distribution is blocked while any of the nine sources is UNKNOWN. The release manifest records `public_distribution_allowed` and lists the blocking sources. See `data_v2/release.py` (`SOURCE_REDISTRIBUTION_STATUS` and `distribution_gate`).

## Status update 2026-12-20: hospital capability enrichment sources (WS7)

Checked on 2026-12-20. This section records status only. It does not grant any licence.

| Source id | Publisher | URL | Robots / terms check | Licence status | Use in this run |
|---|---|---|---|---|---|
| `CMCHIS_TPA_EMPANELMENT_2026_12_19` (`tpa-hospitals-2026-12-19.csv`) | CMCHIS, Tamil Nadu | https://cmchistn.com/empanelment | Earlier terms check (2026-12-19) found no terms text. Not re-checked. | UNKNOWN (`permission_unresolved_local_only`) | Specialty scheme flags only, mapped through `config/v2/aliases.yaml`. Local, not published. |
| TN Health and Family Welfare policy note 2024-25 (`cms.tn.gov.in/cms_migrated/document/docfiles/hfw_e_pn_2024_25.pdf`) | Government of Tamil Nadu | as given | `cms.tn.gov.in/robots.txt` returns 404 (no file). Reuse terms not stated in the fetched text. | UNKNOWN | Read for context only. Aggregate counts (for example "94 TAEI centres"). Not attributed to any named hospital, so not used as row evidence. |
| MoHFW Trauma Care facilities list (`main.mohfw.gov.in/sites/default/files/List%20of%20Trauma%20Care.pdf`) | MoHFW | as given | Not reachable: DNS lookup failed from this environment (2026-12-20). robots.txt not checked. | UNKNOWN | Not used. Blocked by connectivity. |
| TN medical college sites (`tmctnj.tn.gov.in`, `kmc.tn.gov.in`, `mmcrgggh.tn.gov.in`) | Medical colleges, Tamil Nadu | as given | robots.txt not fetched. Hosts timed out at connect (2026-12-20). | UNKNOWN | Not used. Blocked by connectivity. |
| `cmccbe.ac.in`, `tvmc.ac.in` | Colleges (Coimbatore, Tirunelveli) | as given | robots.txt for cmccbe allows crawling. tvmc is a JavaScript shell with no text in the HTML. | UNKNOWN | Not used. Coimbatore site identity is ambiguous (not confirmed as the government college). |

Aggregators, review sites and news reports were not used as capability evidence.

Result: no web snapshot passed the verification rules in `scripts/v2/enrich_sources_web.py` on 2026-12-20. Scheme-specialty rows come from the local CMCHIS list only. No emergency or trauma capability has documented evidence yet.

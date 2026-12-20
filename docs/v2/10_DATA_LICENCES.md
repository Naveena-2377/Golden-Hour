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

## Status update 2026-12-20: second enrichment pass for trauma and emergency evidence

Checked on 2026-12-20. Status only. No licence is granted by this section.

Searches used: 6 of 40 (standard mode only; extended not needed for this pass).

| Route tried | Host | Robots / terms | Outcome |
|---|---|---|---|
| TN NHM ECRC page (mental-health facilities, not trauma) | nhm.tn.gov.in | robots allows the page | Snapshot saved as context only. Not a trauma or emergency source. Not registered. |
| Coimbatore district health page | coimbatore.nic.in/health/ | robots 204 (no rules). Policies: reproduction only with permission by email | Registered. Names "24 hours Trauma Care Service" at GHQH Pollachi and GH Mettupalayam. No row written: identity not high. |
| Coimbatore hospital page, Government Hospital Mettupalayam | coimbatore.nic.in/public-utility/... | same as above | Registered. Address (120, Coimbatore Main Road) conflicts with the directory address (Ooty Main Road). Not high. |
| Tiruvarur DMRHS district page | tiruvarur.nic.in | robots 204. Policies: reproduction only with permission by email | Registered. "Trauma Care & Emergency Ward" (12 beds) under the Mannargudi headquarters hospital. No row written: identity is name plus district only (no entity code on the page). |
| DMRHS facility profile cards | tncea.dmrhs.tn.gov.in | root robots returns 404 (no file). Terms not read | Not used. Cards show bed strength and district only, no trauma wording. |
| NHM TAEI pages and G.O.s | nhm.tn.gov.in | robots allows | Counts only (for example 132 TAEI centres). No named hospital list. Not used as row evidence. |
| NABH accredited lists | portal.nabh.co and mirrors | not read | Accreditation is not a trauma or emergency capability. Not used. |
| NQAS lists | not located | n/a | No official NQAS list was found. |
| MoHFW trauma list, TN medical college sites | (earlier pass) | blocked earlier | Not retried. |

Rows written by capability code: 0. Hospitals with documented emergency or trauma evidence: 0.

Candidates pending high identity (not written): NK48-182 (Mannargudi headquarters, trauma_care). NK48-3 (Mettupalayam, trauma_care) has a conflicting address. TAEI-048 (Pollachi) is still identity_review_required. To make a row possible, an official page must carry the CMCHIS entity code or an exact name plus address match.

Local files (git-ignored): `data/statewide/raw/downloads-2026-12-20/web/` (snapshots with sha256 in Source_Registry.csv), `data/statewide/enriched/web_evidence_input.json`. The overlay was rebuilt in the documented order (enrich_hospitals.py, load_enrichment_overlay.py --release-db, enrich_sources_web.py).

Pack: the statewide overlay pack is written only under `data/out/packs/overlay/` (git-ignored). It is redistribution unresolved. It carries 19 hospitals with documented overlay fields.

## Status update 2026-12-20: bystander first-aid guidance sources

Checked on 2026-12-20. Snapshots are in `data/statewide/raw/downloads-2026-12-20/guidance/` (git-ignored, not committed). This section records status only. It grants no licence. The app shows each card with its source, the retrieval date and a not-clinically-approved label.

| Source | Publisher | URL | Robots / terms check | Result | Licence status | Use in this build |
|---|---|---|---|---|---|---|
| International first aid, resuscitation and education guidelines 2020 (PDF, 133 pp) | IFRC (Geneva) | https://www.ifrc.org/sites/default/files/2022-02/EN_GFARC_GUIDELINES_2020.pdf | `ifrc.org/robots.txt` fetched; no Disallow rule for `/sites/default/files/`. | Downloaded. Sha256 e14ab9db...3ec7 (PDF). Text snapshot sha256 7aa6282b...c98b9. | CONDITIONAL. The document states: "Copies of all or part of this study may be made for non-commercial use, providing the source is acknowledged." Commercial use is not granted. Owner review needed before any release beyond this prototype. | Source of 10 English cards (`config/v2/first_aid_cards.yaml`). Passages are short quotes with attribution. |
| Community First Aid Response pocket guide (WHO, 12 pp) | WHO emergency care | https://cdn.who.int/media/docs/default-source/integrated-health-services-%28ihs%29/csy/cfar-pocketguide.pdf | `cdn.who.int/robots.txt` returns an authentication error (403). Robots check not possible. | Downloaded for reference. | UNKNOWN. No licence text in the document. | Not used for any card. |
| Indian First Aid Manual 2016 (7th ed., English) | Indian Red Cross Society and St John Ambulance Association (India) | https://indianredcross.org/ircs/sites/default/files/FA-manual.pdf | `indianredcross.org/robots.txt` allows all except wp-admin. | Not obtained. The URL redirects to the site homepage. | Not assessed. | Not used. |
| St John Ambulance first aid reference guide (England) | St John Ambulance | https://www.sja.org.uk/globalassets/documents/training/r41041rgv10-first-aid-reference-guide.pdf | `sja.org.uk/robots.txt` allows `/` (disallows `/api/`, `/password`). | Not obtained. The URL returned an HTML page, not a PDF. | Not assessed. | Not used. |
| NDMA first aid resource page | NDMA, India | https://ndma.gov.in/Resources/awareness/First_Aid | `ndma.gov.in/robots.txt` returns 403 to the automated client. | Not obtained. The page returns 404. | Not assessed. | Not used. |
| Vikaspedia Tamil health page on first aid | C-DAC for MeitY (Government of India portal) | https://ta.vikaspedia.in/ | Robots allow `/viewcontent/` for generic agents. | Not obtained. The page body is client-rendered; the path tried returned a redirect status. | Not assessed. | No Tamil card. |
| Tamil Digital Library first-aid book (TVA BOK 0009319) | Tamil Virtual Academy / Tamil Digital Library | https://www.tamildigitallibrary.in/admin/assets/book/TVA_BOK_0009319_முதலுதவி.pdf | No robots file (404 page). | Not obtained. The listed URL returns 404. | Not assessed. | No Tamil card. |

Result: one official-grade English source (IFRC 2020) supplied all cards. No Tamil official source was downloaded, so there is no Tamil card. The API returns "Tamil guidance not available from a sourced document" for Tamil and Tanglish. Scenarios without a sourced card: other or unsure. Heat illness, poisoning and fracture are covered by IFRC sections, but the WHO pocket guide was not used for any card because its licence is unknown.

## Status update 2026-12-20: EDC, TAEI and institutional evidence sources

Checked on 2026-12-20. Local copies are in `data/statewide/raw/downloads-2026-12-20/` (git-ignored, not committed). The register is `data/statewide/enriched/evidence_sources.json` (git-ignored). The register records status only and grants no licence. No snapshot contents are written here. Register test: `tests/python/test_evidence_sources.py`.

Licence status values: `open_licence_verified`, `permission_required_unresolved`, `not_permitted`. No source has `open_licence_verified`. None is `not_permitted`. Every source is `permission_required_unresolved` until a written licence or permission is on file.

| Source | Publisher | Origin | Pages | Text layer | Licence status |
|---|---|---|---|---|---|
| CMCHIS 96th EDC document (96th_EDC.pdf) | CMCHIS, Tamil Nadu | Downloads copy | 8 | No (image only) | permission_required_unresolved |
| CMCHIS 93rd EDC minutes (93rd_EDC_minutes.pdf) | CMCHIS, Tamil Nadu | Downloads copy | 20 | No (image only) | permission_required_unresolved |
| CMCHIS 90th EDC meeting (90th_EDC_Meeting.pdf) | CMCHIS, Tamil Nadu | Downloads copy | 17 | No (image only) | permission_required_unresolved |
| Trauma registry evaluation 2024-25 (TREval_Report_220425.pdf) | TNHSRP and IIT Madras | Downloads copy | 68 | Yes | permission_required_unresolved |
| TAEI G.O. No. 41 (TAEI-G.O.No_.41-HR-dt5.2.20-4.pdf) | Government of Tamil Nadu | Downloads copy | 14 | No (image only) | permission_required_unresolved |
| Kilpauk Medical College, Department of Emergency Medicine page | Kilpauk Medical College | curl, HTML | n/a | HTML text snapshot | permission_required_unresolved |
| GPMCH Pudukkottai, Department of Emergency Medicine page | Government Medical College and Hospital Pudukkottai | curl, HTML | n/a | HTML text snapshot | permission_required_unresolved |
| Madurai Medical College, Emergency Medicine page | Government Madurai Medical College and Hospital | curl, HTML | n/a | HTML text snapshot | permission_required_unresolved |
| IFRC International first aid, resuscitation and education guidelines 2025 | IFRC, Geneva | curl (PDF link on ifrc.org/ar/media/78476) | 594 | Yes | permission_required_unresolved |

Notes:

- **Scanned PDFs.** The four scanned EDC and G.O. files have no text layer. Tesseract is not installed, so no text was extracted. Their hospital-specific content is unread. Do not treat them as evidence until they are OCR'd or read and reviewed by a person.
- **Downloads copies.** The five CMCHIS, TNHSRP and G.O. files were found in the user's Downloads folder and copied into `data/statewide/raw/downloads-2026-12-20/evidence/`. Originals were not moved or edited. Their listed URLs were not fetched.
- **Discovery.** Candidate EDC URLs found by search (81st and 83rd EDC on cmchistn.com) return an HTML application shell, not a PDF, and were not registered. Other search results were for unrelated bodies.
- **Institutional pages.** The three pages were fetched as HTML. Each page was checked for licence text and none was found. Quoted sentences were checked against the saved snapshots. Madurai's page states no bed count.
- **IFRC 2025 guidelines (licence).** The copyright page of the 2025 PDF reads: "Copies of all or part of this study may be made for non-commercial use, providing the source is acknowledged. The IFRC would appreciate receiving details of its use. Requests for commercial reproduction should be directed to the IFRC at secretariat@ifrc.org." No Creative Commons or other open licence is named. Adaptation and translation are not addressed.
- **IFRC 2025 permission needed.** Any adapted content, translation, or distribution beyond non-commercial use with acknowledgement needs written permission from the IFRC Secretariat (secretariat@ifrc.org). Commercial reproduction also needs that permission. The 2020 guidelines licence (see the bystander first-aid section above) does not cover the 2025 edition or any adapted content.
- **Clinical review.** Any card or text derived from these sources needs clinical review before release.

## Addendum 2026-12-20: CMCHIS EDC annexures (OCR) and TAEI G.O. 41

- **Scope.** Hospital capability evidence from the CMCHIS 96th EDC (`96th_EDC.pdf`), 93rd EDC minutes (`93rd_EDC_minutes.pdf`) and 90th EDC meeting (`90th_EDC_Meeting.pdf`). Source ids `CMCHIS_EDC_96TH_2026_04_08`, `CMCHIS_EDC_93RD_2026_01_02`, `CMCHIS_EDC_90TH_2025_09_24`.
- **Method.** Image-only scans OCR'd with Tesseract 5.4 (eng+tam, psm 6, 300 dpi) by `scripts/v2/ocr_evidence_pdfs.py`. The annexure pages that carry hospital capability text were also checked by eye against the page images. Quotes are verified against the saved OCR text, not against the images.
- **Licence.** `permission_required_unresolved`. No licence text was located. The files are local and git-ignored. Overlay rows keep `redistribution = unresolved`. Do not publish quotes or derived tables until permission is confirmed.
- **TREval report** (`TREval_Report_220425.pdf`, text layer). Aggregate and anonymised facility data. It names no hospital with a capability statement, so it yields no rows.
- **TAEI G.O. No. 41** (image only). Staffing and post sanction order with the hospital list and level. It gives no hospital-level capability text, so it yields no capability rows. It remains a designation source only.
- **Not acquired.** The Kilpauk, GPMCH Pudukkottai and Madurai Medical College emergency-page snapshots were not present under `data/statewide/raw/downloads-2026-12-20/web/` at the time of this run.
- **Clinical review.** Capability rows are documentary facts from annexures. They are not confirmation of current operation or of clinical capability. Clinical review is required before any referral use beyond decision support.

## Bulk sources appended 2026-12-20 (register: data/statewide/raw/bulk/register.json)

Files are stored under `data/statewide/raw/bulk/` (git-ignored, local only). This section records what was downloaded, the sha256 and byte counts of each file, the licence text found, and the status. Hashes and counts were computed from the local files. Only the register, this document and the tests are tracked. Restricted and unlicensed data is not redistributed. This is not legal advice.

Status values as above, plus `open_licence_verified` and `attribution_share_alike` (ODbL) for the sources where the licence text was read. Anything unclear is `permission_required_unresolved`: usable locally for leads only.

| Id | Source and publisher | URL | Retrieved | Downloaded | Licence status | Licence text (quoted) |
|---|---|---|---|---|---|---|
| `vf_hackathon_india_large` | Virtue Foundation facility dataset, republished by Ekagraj/PramanaCare.ai (GitHub) | https://raw.githubusercontent.com/Ekagraj/PramanaCare.ai/main/VF_Hackathon_Dataset_India_Large.xlsx | 2026-12-20 | yes, 4,942,481 bytes, 10,000 data rows, 41 columns, 630 Tamil Nadu rows (exact match) | permission_required_unresolved | No LICENSE file in repo; GitHub licence API returned "Not Found" (404). |
| `hf_tn_govt_health_facilities` | Tamil Nadu Government Health Facilities, lildosa (Hugging Face) | https://huggingface.co/datasets/lildosa/tamil-nadu-government-health-facilities | 2026-12-20 | yes, CSV 532,433 bytes, JSON 1,084,437 bytes, 2,398 facility records | attribution_share_alike | "This dataset is released under the **Open Database License (ODbL)**. Where applicable, users should follow the attribution and share-alike requirements of the underlying OpenStreetMap data." |
| `nic_india_health_facilities` | NIC HealthGIS point dataset, republished in yashveeeeeeer/india-geodata (GitHub release `healthcare/facilities`) | https://github.com/yashveeeeeeer/india-geodata/releases/download/healthcare/facilities/INDIA_HEALTH_FACILITIES_NIC.geojson | 2026-12-20 | yes, 49,502,037 bytes, 147,957 features, 6,072 with state TAMIL NADU | permission_required_unresolved | Repo README: "[India Open Government License](https://www.data.gov.in/Godl)". The licence body could not be read: curl returned only the page title, WebFetch returned HTTP 403. The repo LICENSE (CC BY 4.0) covers the repo structure only. |
| `hdx_ind_health_facilities_osm` | HOT, Humanitarian Data Exchange (OSM data) | https://data.humdata.org/dataset/hotosm_ind_health_facilities | 2026-12-20 | yes, GeoJSON zip 9,533,784 bytes (139,664 features, India); quality report 29,878 bytes. No Tamil Nadu-only file; no state attribute, so a TN subset needs a spatial filter (not done). | attribution_share_alike | "license_title": "Open Database License (ODC-ODbL)", "license_url": "https://opendatacommons.org/licenses/odbl/1-0/". HDX record also shows "isopen": false. |
| `nhd_hospital_directory` | National Hospital Directory, data.gov.in (MoHFW / NIHFW) | https://www.data.gov.in/catalog/hospital-directory-national-health-portal | 2026-12-20 | **no**. The download is behind a "Please Login" gate. api.data.gov.in returned HTTP 400 with no api-key. Login was not bypassed. | permission_required_unresolved | Licence body not retrieved. Footer links "GODL FAQ" and "Terms of Use". |
| `insurer_new_india_pd_march_2025` | New India Assurance public disclosure, March 2025 | https://www.newindia.co.in/assets/docs/public-disclosure/Public%20Disclosure%20March_2025.pdf | 2026-12-20 | yes, 3,310,628 bytes, 74 pages, IRDAI format | permission_required_unresolved | No licence or reuse statement found. |
| `insurer_new_india_pd_march_2024` | New India Assurance public disclosure, March 2024 | https://www.newindia.co.in/assets/docs/public-disclosure/Public%20Disclosure%20March%2020241312.pdf | 2026-12-20 | yes, 3,786,210 bytes, 76 pages, includes NL-48 annexure | permission_required_unresolved | No licence or reuse statement found. |
| `insurer_paramount_tpa_nia_fy2324` | Paramount Health Services and Insurance TPA, FY 2023-24 (NIAC) | https://www.paramounttpa.com/home/Download/Public%20Disclosures/Paramount%20Health%20Services%20Insurance%20TPA%20Pvt.%20Ltd%20FY%2023-24-(NIAC).pdf | 2026-12-20 | yes, 3,999,686 bytes, 83 pages, includes NL-48 annexure | permission_required_unresolved | No licence or reuse statement found. |
| `insurer_sbi_general_policy_doc_a` / `_b` | SBI General Insurance policy wordings (content.sbigeneral.in) | https://content.sbigeneral.in/uploads/c1a9fd5b16a043e990ded0d004fc4a90.pdf ; .../a370272f732749999e7c19e82e38ad7c.pdf | 2026-12-20 | yes, 605,987 bytes (31 pages) and 438,003 bytes (27 pages). These are policy wordings, not network quality disclosures. | permission_required_unresolved | No licence statement. |
| `insurer_indusind_network_parameters` | IndusInd General network hospital parameters | (none located) | 2026-12-20 | **no**. No PDF found. Search returned Policybazaar listings and a claim form only. | permission_required_unresolved | Not retrieved. |
| `insurer_cloudfront_network_standards_2023_24` | Cloudfront 2023-24 network standards | (none given or located) | 2026-12-20 | **no**. No URL was supplied, and search found no such document. | permission_required_unresolved | Not retrieved. |

Attribution strings for each source are recorded in `data/statewide/raw/bulk/register.json` under `attribution`. The GODL licence page capture is kept as `india_geodata/godl_page.html` for evidence. It contains only the page title.

Open items: the NHD catalogue needs a registered login or API key from an authorised team member. The IndusInd and cloudfront PDFs need exact URLs. The NIC GODL licence body needs to be read from a non-blocked source. The Virtue Foundation and insurer PDFs need written permission before any public use.

## Insurer disclosures text and evidence pass, 2026-12-20

- **Scope.** Five PDFs in `data/statewide/raw/bulk/insurer_disclosures/`: New India Assurance public disclosure March 2025 and March 2024, Paramount TPA FY 2023-24 (NIAC), and SBI General policy wordings A and B. Extracted text is saved per page under `data/statewide/raw/bulk/insurer_text/` (git-ignored). Script: `scripts/v2/extract_insurer_evidence.py`.
- **Licence.** `permission_required_unresolved` for all five. No licence or reuse statement was found. Quotes and rows stay local in `data/statewide/enriched/` (git-ignored) and must not be published.
- **Text layer.** New India 2025 and 2024, and SBI A and B: full text layer. Paramount: pages 74 to 83 have no text layer (vector-drawn pages, not extractable without OCR); pages 1 to 73 extracted.
- **Content.** The disclosures carry no hospital-level data: no hospital names, bed counts, ICU counts, doctor counts, specialist lists or accreditation. The NL-48 tables are insurer, branch and state claims and grievance statistics. The SBI wordings contain only generic hospital definitions. Result: zero Tamil Nadu hospital identity matches and zero insurer capability or numeric rows.
- **Outputs.** `insurer_evidence.csv`, `insurer_numeric_fields.csv`, `insurer_identity_review.csv` and `insurer_extraction_summary.json` in `data/statewide/enriched/` (local). Every row carries the licence status and a quote verified as a substring of the saved text.

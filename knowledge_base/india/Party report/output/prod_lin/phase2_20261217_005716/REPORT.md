# Party Report check - FAIL

- Environment: prod_lin
- Report: Logisteed- SEEDED-PARTY-REPORT-TEST .xlsx
- Pre-alert used: IPA/20/2026-27
- Run: 17-12-2026 00:58

| Org. Code | Dropdown | Expected | Verdict | Detail |
|---|---|---|---|---|
| AVIENTEK FZCO | Master Shipper ID | not listed | PASS | not listed, as expected |
| AVIENTEK FZCO | House Shipper ID | not listed | PASS | not listed, as expected |
| AVIENTEK FZCO | House Consignee ID | listed | PASS | listed once with the report's details |
| UNIINDTIR | Master Shipper ID | not listed | PASS | not listed, as expected |
| UNIINDTIR | House Shipper ID | not listed | PASS | not listed, as expected |
| UNIINDTIR | House Consignee ID | listed | FAIL | not found: the party was not created in this dropdown |
| DUMMY123 | Master Shipper ID | listed | PASS | listed once with the report's details |
| DUMMY123 | House Shipper ID | not listed | PASS | not listed, as expected |
| DUMMY123 | House Consignee ID | not listed | PASS | not listed, as expected |
| NEGALLN01 | Master Shipper ID | not listed | PASS | not listed, as expected |
| NEGALLN01 | House Shipper ID | not listed | PASS | not listed, as expected |
| NEGALLN01 | House Consignee ID | not listed | PASS | not listed, as expected |
| NEGBLANK1 | Master Shipper ID | not listed | PASS | not listed, as expected |
| NEGBLANK1 | House Shipper ID | not listed | PASS | not listed, as expected |
| NEGBLANK1 | House Consignee ID | not listed | PASS | not listed, as expected |
| ASAKASBKK4 | Master Shipper ID | not listed | PASS | not listed, as expected |
| ASAKASBKK4 | House Shipper ID | listed | FAIL | not found: the party was not created in this dropdown |
| ASAKASBKK4 | House Consignee ID | not listed | PASS | not listed, as expected |
| MULTICC01 | Master Shipper ID | not listed | PASS | not listed, as expected |
| MULTICC01 | House Shipper ID | listed | FAIL | not found: the party was not created in this dropdown |
| MULTICC01 | House Consignee ID | listed | PASS | listed once with the report's details |
| MULTIALL1 | Master Shipper ID | listed | PASS | listed once with the report's details |
| MULTIALL1 | House Shipper ID | listed | FAIL | not found: the party was not created in this dropdown |
| MULTIALL1 | House Consignee ID | listed | FAIL | not found: the party was not created in this dropdown |

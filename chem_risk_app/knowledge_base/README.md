# Laboratory knowledge base

Documents in this folder are indexed for retrieval (RAG) and offered to the AI
when it drafts the laboratory-practice parts of a risk assessment: handling,
storage, waste, emergency arrangements, users exposed and duration of contact.

| Folder | Put here |
| --- | --- |
| `sops/` | Standard Operating Procedures (handling, spill response, waste, storage) |
| `approved_assessments/` | Chemical risk assessments already approved by the laboratory |
| `reference/` | Reference material, e.g. the GHS Annex 3 list of H- and P-statements |

Supported formats: PDF, DOCX, TXT, MD. This README is not indexed.

The index is rebuilt automatically when a file is added, changed or removed.

**Hazard data is never taken from this folder.** H-statements, P-statements,
classifications and first-aid advice always come from the manufacturer's own
SDS / IFU that the user uploads.

Do not commit documents that are confidential to the laboratory to a public
repository. On a server, mount this folder as a volume instead.

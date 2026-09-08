import { DATABASE_TITLE, SITE_URL } from './site'

export const CITATION_FORMATS = ['Plain text', 'BibTeX', 'RIS', 'CSL-JSON'] as const
export type CitationFormat = typeof CITATION_FORMATS[number]

export function databaseCitations(accessDate: string): Record<CitationFormat, string> {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(accessDate) || !Number.isFinite(Date.parse(accessDate)) || new Date(accessDate).toISOString().slice(0, 10) !== accessDate) throw new Error('Enter a valid access date.')
  const [year, month, day] = accessDate.split('-').map(Number)
  return {
    'Plain text': `O'Meara, John S. (n.d.). ${DATABASE_TITLE} [Database]. ${SITE_URL}. Accessed ${accessDate}.`,
    BibTeX: `@misc{omeara_openmpra,\n  author = {O'Meara, John S.},\n  title = {{OpenMPRA}: a continuously updated database of massively parallel reporter assay studies},\n  howpublished = {Online database},\n  url = {${SITE_URL}},\n  urldate = {${accessDate}},\n  note = {Accessed ${accessDate}}\n}`,
    RIS: `TY  - ELEC\nAU  - O'Meara, John S.\nTI  - ${DATABASE_TITLE}\nUR  - ${SITE_URL}\nY2  - ${year}/${String(month).padStart(2, '0')}/${String(day).padStart(2, '0')}\nN1  - Continuously updated database; accessed ${accessDate}.\nER  -`,
    'CSL-JSON': JSON.stringify({ id: 'omeara_openmpra', type: 'webpage', title: DATABASE_TITLE, author: [{ family: "O'Meara", given: 'John S.' }], URL: SITE_URL, accessed: { 'date-parts': [[year, month, day]] }, note: 'Continuously updated database' }, null, 2),
  }
}

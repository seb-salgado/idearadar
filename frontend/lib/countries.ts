/**
 * The App Store countries a watchlist can read: the same list as
 * backend/countries.py, with a flag for each in public/flags. Only type
 * imports, so it also runs under plain `node` (tests/).
 */
import type { Limits } from "./types.ts"

export const MAX_COUNTRIES = 10

export const COUNTRIES: [code: string, name: string][] = [
  ["us", "United States"],
  ["ar", "Argentina"],
  ["au", "Australia"],
  ["at", "Austria"],
  ["be", "Belgium"],
  ["br", "Brazil"],
  ["ca", "Canada"],
  ["cl", "Chile"],
  ["co", "Colombia"],
  ["cz", "Czechia"],
  ["dk", "Denmark"],
  ["eg", "Egypt"],
  ["fi", "Finland"],
  ["fr", "France"],
  ["de", "Germany"],
  ["gr", "Greece"],
  ["hk", "Hong Kong"],
  ["hu", "Hungary"],
  ["in", "India"],
  ["id", "Indonesia"],
  ["ie", "Ireland"],
  ["il", "Israel"],
  ["it", "Italy"],
  ["jp", "Japan"],
  ["my", "Malaysia"],
  ["mx", "Mexico"],
  ["nl", "Netherlands"],
  ["nz", "New Zealand"],
  ["no", "Norway"],
  ["pe", "Peru"],
  ["ph", "Philippines"],
  ["pl", "Poland"],
  ["pt", "Portugal"],
  ["ro", "Romania"],
  ["sa", "Saudi Arabia"],
  ["sg", "Singapore"],
  ["za", "South Africa"],
  ["kr", "South Korea"],
  ["es", "Spain"],
  ["se", "Sweden"],
  ["ch", "Switzerland"],
  ["tw", "Taiwan"],
  ["th", "Thailand"],
  ["tr", "Turkey"],
  ["ua", "Ukraine"],
  ["ae", "United Arab Emirates"],
  ["gb", "United Kingdom"],
  ["vn", "Vietnam"],
]
const NAMES = new Map(COUNTRIES)
const DEFAULT = "us"

export const countryName = (code: string) => NAMES.get(code) ?? code.toUpperCase()

/** The countries it reads. Left out, it's the US. */
export const countriesOf = (limits?: Pick<Limits, "countries"> | null): string[] => limits?.countries?.length ? limits.countries : [DEFAULT]

/** In the list's order, which is how they're saved. */
export const inOrder = (codes: string[]) => COUNTRIES.map(([code]) => code).filter(c => codes.includes(c))

/** The limits with other countries, in the list's order and without the
 *  default, as the server saves them. */
export function withCountries(current: Limits, codes: string[]): Limits {
  const limits = { ...current }
  delete limits.countries
  const picked = inOrder(codes)
  return !picked.length || (picked.length === 1 && picked[0] === DEFAULT) ? limits : { ...limits, countries: picked }
}

/** The ones whose name has the words, or whose code is them. */
export function findCountries(query: string) {
  const words = query.trim().toLowerCase()
  return COUNTRIES.filter(([code, name]) => name.toLowerCase().includes(words) || code === words)
}

/** Where reviews are mostly written in English, as in backend/countries.py. */
export const ENGLISH = new Set(["us", "gb", "ca", "au", "ie", "nz", "sg", "za", "in", "ph"])

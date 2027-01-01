/** A date as the date picker and the table's date cells write it. Apart from the
 *  picker, which the table only loads when it draws one. */

// Formatters are costly to build (each reads the locale's data) and a table
// of date cells built several per cell on every render: one per locale and
// option set, kept.
const DATE_FORMATS = new Map<string, Intl.DateTimeFormat>();
export function dateFormat(locale?: string, options?: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const key = `${locale ?? ""}|${options ? JSON.stringify(options) : ""}`;
  let format = DATE_FORMATS.get(key);
  if (!format) {
    format = new Intl.DateTimeFormat(locale, options);
    DATE_FORMATS.set(key, format);
  }
  return format;
}

export interface LabelPart {
  type: Intl.DateTimeFormatPartTypes;
  value: string;
}

export function singleLabelOptions(withYear: boolean): Intl.DateTimeFormatOptions {
  return {
    weekday: "short",
    month: "short",
    day: "numeric",
    ...(withYear ? { year: "numeric" } : {}),
  };
}

/** A date's label as parts, in the locale's order. */
export function labelParts(date: Date, locale: string | undefined, options: Intl.DateTimeFormatOptions) {
  const parts = dateFormat(locale, options).formatToParts(date);
  return parts.map(
    (part, i): LabelPart =>
      // Drop the comma English puts after the weekday: "Wed Oct 21".
      part.type === "literal" && parts[i - 1]?.type === "weekday"
        ? { type: part.type, value: part.value.replace(",", "") }
        : { type: part.type, value: part.value }
  );
}

/** `Wed Oct 21`, or `Wed Oct 21, 2027` outside the current year. */
export function formatDateLabel(date: Date, locale?: string, now = new Date()): string {
  const withYear = date.getFullYear() !== now.getFullYear();
  return labelParts(date, locale, singleLabelOptions(withYear))
    .map((part) => part.value)
    .join("");
}

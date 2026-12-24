export const module_table_columns = ['Name', 'Besitzer', 'Freigabe', 'Stand', 'Geändert']

// Cell padding (2 × --space-3 = 24px) in characters of the table font (JetBrains Mono: 0.6em advance at 12px).
const padding_chars = 24 / (0.6 * 12)

/**
 * Widths in percent for "Besitzer", "Freigabe", "Stand" and "Geändert", shared by all tables of a module.
 * Like the automatic table layout, each column gets the share of its longest text (header included) across all rows;
 * "Name" takes the rest.
 */
export function module_column_widths(rows: readonly (readonly string[])[]): string[] {
  const lengths = module_table_columns.map((header, index) =>
    Math.max([...header].length, ...rows.map(row => [...(row[index] ?? '')].length)) + padding_chars)
  const total = lengths.reduce((sum, length) => sum + length, 0)
  return lengths.slice(1).map(length => `${(100 * length / total).toFixed(2)}%`)
}

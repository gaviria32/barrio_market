/**
 * Formatea un número entero a moneda colombiana (COP) sin decimales.
 * Ej: 39000 -> "$ 39.000"
 */
export function formatCOP(amount: number): string {
  if (isNaN(amount) || amount === null || amount === undefined) {
    return '$ 0';
  }
  const formatted = Math.round(amount)
    .toString()
    .replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  return `$ ${formatted}`;
}

/**
 * Formatea cantidades numéricas enteras con separador de miles.
 */
export function formatNumber(n: number): string {
  if (isNaN(n) || n === null || n === undefined) {
    return '0';
  }
  return Math.round(n)
    .toString()
    .replace(/\B(?=(\d{3})+(?!\d))/g, '.');
}

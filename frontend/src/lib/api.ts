import { getTelegramInitData } from './telegram';

export interface InicioData {
  greeting_name: string;
  date_formatted: string;
  store_name: string;
  ventas_del_dia: number;
  dinero_recibido: number;
  gastos_pagados: number;
  fiados_pendientes: number;
  abonos_del_dia: number;
  stock_alert: {
    has_alert: boolean;
    low_count: number;
    out_count: number;
    message: string;
  };
}

export interface ProductItem {
  id: number;
  name: string;
  category: string;
  presentation: string;
  cost: number;
  price: number;
  formatted_price: string;
  current_stock: number;
  min_stock: number;
  status: 'normal' | 'bajo' | 'agotado';
  display_status: string;
  units_below_min: number;
}

export interface InventarioData {
  total_count: number;
  categories: string[];
  products: ProductItem[];
}

export interface ProductDetailData extends ProductItem {
  formatted_cost: string;
  reponer_msg: string;
}

export interface SaleSummaryItem {
  id: number;
  consecutive_number: number;
  invoice_code: string;
  formatted_datetime: string;
  formatted_time: string;
  total: number;
  formatted_total: string;
  payment_method: string;
  status: string;
  badge_label: string;
  badge_color: 'green' | 'blue' | 'red';
  customer_name: string | null;
  products_summary: string;
}

export interface VentasData {
  period: string;
  period_label: string;
  sales_count: number;
  total_sales: number;
  formatted_total_sales: string;
  fiados_total: number;
  formatted_fiados_total: string;
  sales: SaleSummaryItem[];
}

export interface SaleDetailItem {
  product_name: string;
  presentation: string;
  quantity: number;
  unit_price: number;
  formatted_unit_price: string;
  subtotal: number;
  formatted_subtotal: string;
}

export interface VentaDetailData {
  id: number;
  invoice_code: string;
  formatted_datetime: string;
  total: number;
  formatted_total: string;
  payment_method: string;
  status: string;
  customer_name: string | null;
  dinero_recibido: number;
  formatted_dinero_recibido: string;
  pendiente_por_cobrar: number;
  formatted_pendiente_por_cobrar: string;
  items: SaleDetailItem[];
}

export interface TopProductItem {
  name: string;
  quantity: number;
  total: number;
  formatted_total: string;
}

export interface DailySaleBar {
  date_str: string;
  day_number: number;
  day_name: string;
  total: number;
  formatted_total: string;
}

export interface ReportesData {
  period: 'hoy' | 'semana' | 'mes';
  period_label: string;
  cards?: {
    ventas_del_dia: number;
    dinero_recibido: number;
    gastos_pagados: number;
    fiados_pendientes: number;
  };
  top_products?: TopProductItem[];
  stock_alert?: {
    has_alert: boolean;
    low_count: number;
    out_count: number;
    message: string;
  };
  daily_sales?: DailySaleBar[];
  period_totals?: {
    vendido: number;
    dinero_recibido: number;
    gastos_pagados: number;
    fiados_pendientes_actual: number;
  };
}

export interface FiadoCustomerItem {
  id: number;
  name: string;
  document_id: string | null;
  phone: string | null;
  pending_balance: number;
  formatted_pending_balance: string;
  last_movement_text: string;
}

export interface FiadosData {
  total_pendiente: number;
  formatted_total_pendiente: string;
  customers_count: number;
  customers: FiadoCustomerItem[];
}

export interface CustomerMovement {
  date: string;
  formatted_date: string;
  type: 'fiado' | 'abono';
  title: string;
  amount: number;
  formatted_amount: string;
  is_addition: boolean;
  subtext: string;
}

export interface FiadoCustomerDetailData {
  customer: {
    id: number;
    name: string;
    document_id: string | null;
    phone: string | null;
    pending_balance: number;
    formatted_pending_balance: string;
  };
  movements: CustomerMovement[];
}

export interface GastosCajaData {
  date_formatted: string;
  dinero_recibido: {
    total_recibido: number;
    formatted_total_recibido: string;
    entradas_ventas: number;
    formatted_entradas_ventas: string;
    entradas_abonos: number;
    formatted_entradas_abonos: string;
    ventas_efectivo: number;
    ventas_transferencia: number;
  };
  gastos_pagados: {
    total_gastos: number;
    formatted_total_gastos: string;
    gastos_efectivo: number;
    gastos_transferencia: number;
    items: Array<{
      id: number;
      concept: string;
      category: string;
      amount: number;
      formatted_amount: string;
      payment_method: string;
      formatted_time: string;
      formatted_date: string;
      description: string | null;
    }>;
  };
}

export interface EntradasCajaData {
  date_formatted: string;
  total_recibido: number;
  formatted_total_recibido: string;
  por_ventas: number;
  formatted_por_ventas: string;
  por_abonos: number;
  formatted_por_abonos: string;
  items: Array<{
    id: number;
    concept: string;
    amount: number;
    formatted_amount: string;
    payment_method: string;
    formatted_time: string;
    tag: string;
  }>;
}

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '';

async function fetchFromApi<T>(path: string): Promise<T> {
  const initData = getTelegramInitData();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  };
  if (initData) {
    headers['Authorization'] = `tma ${initData}`;
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: 'GET',
    headers,
  });

  if (!response.ok) {
    if (response.status === 401) {
      throw new Error('AUTH_EXPIRED');
    }
    const errData = await response.json().catch(() => null);
    throw new Error(errData?.detail || `Error del servidor (${response.status})`);
  }

  return response.json();
}

export const api = {
  getInicio: () => fetchFromApi<InicioData>('/api/miniapp/inicio'),
  getInventario: (search?: string, category?: string, status?: string) => {
    const params = new URLSearchParams();
    if (search) params.append('search', search);
    if (category) params.append('category', category);
    if (status) params.append('status', status);
    const qs = params.toString();
    return fetchFromApi<InventarioData>(`/api/miniapp/inventario${qs ? `?${qs}` : ''}`);
  },
  getInventarioDetail: (id: number) => fetchFromApi<ProductDetailData>(`/api/miniapp/inventario/${id}`),
  getVentas: (period: 'hoy' | 'semana' | 'mes', search?: string) => {
    const params = new URLSearchParams({ period });
    if (search) params.append('search', search);
    return fetchFromApi<VentasData>(`/api/miniapp/ventas?${params.toString()}`);
  },
  getVentaDetail: (id: number) => fetchFromApi<VentaDetailData>(`/api/miniapp/ventas/${id}`),
  getReportes: (period: 'hoy' | 'semana' | 'mes') => fetchFromApi<ReportesData>(`/api/miniapp/reportes?period=${period}`),
  getFiados: (search?: string) => {
    const params = new URLSearchParams();
    if (search) params.append('search', search);
    const qs = params.toString();
    return fetchFromApi<FiadosData>(`/api/miniapp/fiados${qs ? `?${qs}` : ''}`);
  },
  getFiadoCustomer: (id: number) => fetchFromApi<FiadoCustomerDetailData>(`/api/miniapp/fiados/${id}`),
  getGastosCaja: () => fetchFromApi<GastosCajaData>('/api/miniapp/gastos-caja'),
  getEntradasCaja: () => fetchFromApi<EntradasCajaData>('/api/miniapp/entradas-caja'),
};

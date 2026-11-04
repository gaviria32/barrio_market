import React, { useEffect, useState } from 'react';
import { api, type VentasData, type SaleSummaryItem, type VentaDetailData } from '../lib/api';
import { LoadingSkeleton, ErrorView } from '../components/ui/Feedback';
import { getTelegramWebApp } from '../lib/telegram';
import { Search, ChevronRight, ArrowLeft } from 'lucide-react';

export const VentasScreen: React.FC = () => {
  const [period, setPeriod] = useState<'hoy' | 'semana' | 'mes'>('hoy');
  const [data, setData] = useState<VentasData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');

  // Detalle
  const [selectedSaleId, setSelectedSaleId] = useState<number | null>(null);
  const [detailData, setDetailData] = useState<VentaDetailData | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const loadSales = () => {
    setLoading(true);
    setError(null);
    api
      .getVentas(period, search || undefined)
      .then((res) => {
        setData(res);
        setLoading(false);
      })
      .catch((err) => {
        setError(err.message);
        setLoading(false);
      });
  };

  useEffect(() => {
    loadSales();
  }, [period]);

  // Manejar el botón Atrás nativo de Telegram
  useEffect(() => {
    const tg = getTelegramWebApp();
    if (!tg) return;

    if (selectedSaleId !== null) {
      tg.BackButton.show();
      const handleBack = () => {
        setSelectedSaleId(null);
        setDetailData(null);
      };
      tg.BackButton.onClick(handleBack);
      return () => {
        tg.BackButton.offClick(handleBack);
        tg.BackButton.hide();
      };
    } else {
      tg.BackButton.hide();
    }
  }, [selectedSaleId]);

  const handleOpenDetail = (sale: SaleSummaryItem) => {
    setSelectedSaleId(sale.id);
    setDetailLoading(true);
    api
      .getVentaDetail(sale.id)
      .then((res) => {
        setDetailData(res);
        setDetailLoading(false);
      })
      .catch((err) => {
        setError(err.message);
        setDetailLoading(false);
      });
  };

  const handleBackToList = () => {
    setSelectedSaleId(null);
    setDetailData(null);
  };

  // Render detalle de venta
  if (selectedSaleId !== null) {
    if (detailLoading) return <LoadingSkeleton />;
    if (!detailData) return <ErrorView message="No se pudo cargar la venta" onRetry={() => setSelectedSaleId(null)} />;

    return (
      <div style={{ padding: 16 }}>
        <button
          onClick={handleBackToList}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            background: 'none',
            border: 'none',
            color: 'var(--tg-button, #2563eb)',
            fontSize: 14,
            fontWeight: 500,
            cursor: 'pointer',
            marginBottom: 16,
            padding: 0,
          }}
        >
          <ArrowLeft size={16} /> Volver a ventas
        </button>

        <div style={{ marginBottom: 16 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
            <span className={`badge badge-${detailData.status === 'anulada' ? 'red' : detailData.payment_method === 'fiado' ? 'blue' : 'green'}`}>
              {detailData.status === 'anulada'
                ? 'Venta Anulada'
                : detailData.payment_method === 'fiado'
                ? `Fiado · ${detailData.customer_name || ''}`
                : detailData.payment_method === 'transferencia'
                ? 'Transferencia'
                : 'Efectivo'}
            </span>
            <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>{detailData.invoice_code}</span>
          </div>
          <h1 style={{ fontSize: 24, fontWeight: 700, color: 'var(--tg-text)' }}>{detailData.formatted_total}</h1>
          <p style={{ fontSize: 13, color: 'var(--text-muted)' }}>{detailData.formatted_datetime}</p>
        </div>

        {/* Tarjetas de dinero recibido vs fiado pendiente */}
        {detailData.payment_method === 'fiado' && (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 18 }}>
            <div className="card">
              <div className="card-title">Dinero recibido</div>
              <div className="card-value" style={{ color: 'var(--color-green)' }}>
                {detailData.formatted_dinero_recibido}
              </div>
            </div>
            <div className="card">
              <div className="card-title">Pendiente por cobrar</div>
              <div className="card-value" style={{ color: 'var(--color-blue)' }}>
                {detailData.formatted_pendiente_por_cobrar}
              </div>
            </div>
          </div>
        )}

        {/* Desglose de productos */}
        <div style={{ marginBottom: 20 }}>
          <h3 style={{ fontSize: 15, fontWeight: 600, color: 'var(--tg-text)', marginBottom: 10 }}>
            Productos ({detailData.items.length})
          </h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {detailData.items.map((it, idx) => (
              <div
                key={idx}
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  padding: '10px 12px',
                  backgroundColor: 'var(--card-bg)',
                  border: '1px solid #e5e7eb',
                  borderRadius: 8,
                }}
              >
                <div>
                  <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--tg-text)' }}>
                    {it.product_name}
                  </div>
                  <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                    {it.quantity} x {it.formatted_unit_price} {it.presentation && `(${it.presentation})`}
                  </div>
                </div>
                <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--tg-text)' }}>
                  {it.formatted_subtotal}
                </div>
              </div>
            ))}
          </div>
        </div>

        <div style={{ backgroundColor: 'var(--app-secondary-bg)', border: '1px solid #e5e7eb', borderRadius: 10, padding: 14, fontSize: 13, color: 'var(--text-muted)' }}>
          Para anular esta venta, use el comando <strong>/ventas</strong> en el chat del bot de Telegram.
        </div>
      </div>
    );
  }

  return (
    <div style={{ padding: 16 }}>
      {/* Selector de periodo */}
      <div className="tab-pills" style={{ marginBottom: 16 }}>
        <button
          className={`tab-pill ${period === 'hoy' ? 'active' : ''}`}
          onClick={() => setPeriod('hoy')}
        >
          Hoy
        </button>
        <button
          className={`tab-pill ${period === 'semana' ? 'active' : ''}`}
          onClick={() => setPeriod('semana')}
        >
          Esta semana
        </button>
        <button
          className={`tab-pill ${period === 'mes' ? 'active' : ''}`}
          onClick={() => setPeriod('mes')}
        >
          Este mes
        </button>
      </div>

      {/* Resumen de totales del periodo */}
      {data && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 16 }}>
          <div className="card">
            <div className="card-title">Ventas ({data.sales_count})</div>
            <div className="card-value">{data.formatted_total_sales}</div>
          </div>
          <div className="card">
            <div className="card-title">En fiados</div>
            <div className="card-value" style={{ color: 'var(--color-blue)' }}>
              {data.formatted_fiados_total}
            </div>
          </div>
        </div>
      )}

      {/* Buscador */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          loadSales();
        }}
        style={{ position: 'relative', marginBottom: 14 }}
      >
        <Search
          size={18}
          color='var(--text-muted)'
          style={{ position: 'absolute', left: 12, top: 12 }}
        />
        <input
          type="text"
          className="input-search"
          placeholder="Buscar venta por código o cliente..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </form>

      {/* Lista de ventas */}
      {loading ? (
        <LoadingSkeleton />
      ) : error ? (
        <ErrorView message={error} onRetry={loadSales} />
      ) : data?.sales.length === 0 ? (
        <div style={{ textAlign: 'center', padding: '40px 16px', color: 'var(--text-muted)' }}>
          No se registraron ventas en este periodo.
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {data?.sales.map((s) => (
            <div
              key={s.id}
              onClick={() => handleOpenDetail(s)}
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '12px 14px',
                backgroundColor: 'var(--card-bg)',
                border: '1px solid #e5e7eb',
                borderRadius: 10,
                cursor: 'pointer',
                opacity: s.status === 'anulada' ? 0.6 : 1,
              }}
            >
              <div style={{ flex: 1, minWidth: 0, paddingRight: 8 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span style={{ fontSize: 13, fontWeight: 700, color: 'var(--tg-text)' }}>
                    {s.invoice_code}
                  </span>
                  <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>· {s.formatted_time}</span>
                </div>
                <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  {s.products_summary || 'Venta de productos'}
                </div>
                <span className={`badge badge-${s.badge_color}`} style={{ marginTop: 4 }}>
                  {s.badge_label}
                </span>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <div style={{ fontSize: 15, fontWeight: 700, color: s.status === 'anulada' ? 'var(--text-muted)' : 'var(--tg-text)' }}>
                  {s.formatted_total}
                </div>
                <ChevronRight size={18} color='var(--text-muted)' />
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

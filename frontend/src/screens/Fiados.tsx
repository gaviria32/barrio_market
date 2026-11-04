import React, { useEffect, useState } from 'react';
import { api, type FiadosData, type FiadoCustomerItem, type FiadoCustomerDetailData } from '../lib/api';
import { LoadingSkeleton, ErrorView } from '../components/ui/Feedback';
import { getTelegramWebApp } from '../lib/telegram';
import { Search, ChevronRight, ArrowLeft, ArrowUpRight, ArrowDownLeft } from 'lucide-react';

export const FiadosScreen: React.FC = () => {
  const [data, setData] = useState<FiadosData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');

  // Detalle
  const [selectedCustomerId, setSelectedCustomerId] = useState<number | null>(null);
  const [detailData, setDetailData] = useState<FiadoCustomerDetailData | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const loadFiados = () => {
    setLoading(true);
    setError(null);
    api
      .getFiados(search || undefined)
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
    loadFiados();
  }, []);

  // Manejar el botón Atrás nativo de Telegram
  useEffect(() => {
    const tg = getTelegramWebApp();
    if (!tg) return;

    if (selectedCustomerId !== null) {
      tg.BackButton.show();
      const handleBack = () => {
        setSelectedCustomerId(null);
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
  }, [selectedCustomerId]);

  const handleOpenCustomer = (cust: FiadoCustomerItem) => {
    setSelectedCustomerId(cust.id);
    setDetailLoading(true);
    api
      .getFiadoCustomer(cust.id)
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
    setSelectedCustomerId(null);
    setDetailData(null);
  };

  // Render detalle del cliente
  if (selectedCustomerId !== null) {
    if (detailLoading) return <LoadingSkeleton />;
    if (!detailData) return <ErrorView message="No se pudo cargar el detalle del cliente" onRetry={() => setSelectedCustomerId(null)} />;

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
          <ArrowLeft size={16} /> Volver a fiados
        </button>

        <div style={{ marginBottom: 18 }}>
          <h1 style={{ fontSize: 22, fontWeight: 700, color: 'var(--tg-text)' }}>
            {detailData.customer.name}
          </h1>
          {detailData.customer.document_id && (
            <p style={{ fontSize: 13, color: 'var(--text-muted)' }}>C.C. {detailData.customer.document_id}</p>
          )}
          {detailData.customer.phone && (
            <p style={{ fontSize: 13, color: 'var(--text-muted)' }}>Teléfono: {detailData.customer.phone}</p>
          )}
        </div>

        <div className="card" style={{ marginBottom: 20 }}>
          <div className="card-title">Saldo actual pendiente</div>
          <div className="card-value" style={{ color: 'var(--color-blue)', fontSize: 26 }}>
            {detailData.customer.formatted_pending_balance}
          </div>
          <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4 }}>
            Deuda total acumulada a la fecha
          </div>
        </div>

        {/* Historial de movimientos */}
        <div>
          <h3 style={{ fontSize: 15, fontWeight: 600, color: 'var(--tg-text)', marginBottom: 12 }}>
            Historial de movimientos ({detailData.movements.length})
          </h3>

          {detailData.movements.length === 0 ? (
            <p style={{ fontSize: 13, color: 'var(--text-muted)' }}>No registra movimientos.</p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {detailData.movements.map((m, idx) => (
                <div
                  key={idx}
                  style={{
                    display: 'flex',
                    alignItems: 'flex-start',
                    justifyContent: 'space-between',
                    padding: '12px 14px',
                    backgroundColor: 'var(--card-bg)',
                    border: '1px solid #e5e7eb',
                    borderRadius: 10,
                  }}
                >
                  <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
                    <div
                      style={{
                        width: 32,
                        height: 32,
                        borderRadius: 8,
                        backgroundColor: m.type === 'abono' ? '#dcfce7' : 'var(--info-box-bg)',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        flexShrink: 0,
                      }}
                    >
                      {m.type === 'abono' ? (
                        <ArrowDownLeft size={18} color='var(--color-green)' />
                      ) : (
                        <ArrowUpRight size={18} color='var(--color-blue)' />
                      )}
                    </div>
                    <div>
                      <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--tg-text)' }}>
                        {m.title}
                      </div>
                      <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>{m.formatted_date}</div>
                      <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 2 }}>{m.subtext}</div>
                    </div>
                  </div>

                  <div
                    style={{
                      fontSize: 14,
                      fontWeight: 700,
                      color: m.type === 'abono' ? 'var(--color-green)' : 'var(--color-blue)',
                    }}
                  >
                    {m.formatted_amount}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div style={{ backgroundColor: 'var(--app-secondary-bg)', border: '1px solid #e5e7eb', borderRadius: 10, padding: 14, fontSize: 13, color: 'var(--text-muted)', marginTop: 20 }}>
          Para registrar un nuevo abono a este cliente, use la opción <strong>Clientes y Fiados 📒</strong> en el menú del bot.
        </div>
      </div>
    );
  }

  return (
    <div style={{ padding: 16 }}>
      {/* Resumen superior */}
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="card-title">Total fiados pendientes</div>
        <div className="card-value" style={{ color: 'var(--color-blue)' }}>
          {data?.formatted_total_pendiente || '$ 0'}
        </div>
        <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4 }}>
          {data?.customers_count || 0} clientes con deuda activa
        </div>
      </div>

      {/* Buscador */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          loadFiados();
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
          placeholder="Buscar cliente..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </form>

      {/* Lista de clientes */}
      {loading ? (
        <LoadingSkeleton />
      ) : error ? (
        <ErrorView message={error} onRetry={loadFiados} />
      ) : data?.customers.length === 0 ? (
        <div style={{ textAlign: 'center', padding: '40px 16px', color: 'var(--text-muted)' }}>
          {search ? 'No se encontraron clientes con esa búsqueda.' : 'No hay fiados pendientes en este momento.'}
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {data?.customers.map((c) => (
            <div
              key={c.id}
              onClick={() => handleOpenCustomer(c)}
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '14px',
                backgroundColor: 'var(--card-bg)',
                border: '1px solid #e5e7eb',
                borderRadius: 10,
                cursor: 'pointer',
              }}
            >
              <div>
                <div style={{ fontSize: 15, fontWeight: 600, color: 'var(--tg-text)' }}>{c.name}</div>
                {c.document_id && (
                  <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>C.C. {c.document_id}</div>
                )}
                <span className="badge badge-blue" style={{ marginTop: 4 }}>
                  {c.last_movement_text}
                </span>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <div style={{ fontSize: 15, fontWeight: 700, color: 'var(--color-blue)' }}>
                  {c.formatted_pending_balance}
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

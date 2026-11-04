import React, { useEffect, useState } from 'react';
import { api, type GastosCajaData, type EntradasCajaData } from '../lib/api';
import { LoadingSkeleton, ErrorView } from '../components/ui/Feedback';
import { getTelegramWebApp } from '../lib/telegram';
import { ArrowLeft, ChevronRight, DollarSign, ArrowDownLeft } from 'lucide-react';

interface GastosCajaScreenProps {
  onBackToMas?: () => void;
}

export const GastosCajaScreen: React.FC<GastosCajaScreenProps> = ({ onBackToMas }) => {
  const [data, setData] = useState<GastosCajaData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Subvista para ver detalle de entradas a caja
  const [showEntradas, setShowEntradas] = useState(false);
  const [entradasData, setEntradasData] = useState<EntradasCajaData | null>(null);
  const [entradasLoading, setEntradasLoading] = useState(false);

  const loadData = () => {
    setLoading(true);
    setError(null);
    api
      .getGastosCaja()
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
    loadData();
  }, []);

  // Manejar el botón Atrás nativo de Telegram
  useEffect(() => {
    const tg = getTelegramWebApp();
    if (!tg) return;

    if (showEntradas) {
      tg.BackButton.show();
      const handleBack = () => setShowEntradas(false);
      tg.BackButton.onClick(handleBack);
      return () => {
        tg.BackButton.offClick(handleBack);
        tg.BackButton.hide();
      };
    } else {
      tg.BackButton.hide();
    }
  }, [showEntradas]);

  const handleOpenEntradas = () => {
    setShowEntradas(true);
    setEntradasLoading(true);
    api
      .getEntradasCaja()
      .then((res) => {
        setEntradasData(res);
        setEntradasLoading(false);
      })
      .catch((err) => {
        setError(err.message);
        setEntradasLoading(false);
      });
  };

  // Subvista: Lista de Entradas a Caja
  if (showEntradas) {
    if (entradasLoading) return <LoadingSkeleton />;
    if (!entradasData) return <ErrorView message="No se pudieron cargar las entradas de caja" onRetry={() => setShowEntradas(false)} />;

    return (
      <div style={{ padding: 16 }}>
        <button
          onClick={() => setShowEntradas(false)}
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
          <ArrowLeft size={16} /> Volver a Gastos y Caja
        </button>

        <div style={{ marginBottom: 16 }}>
          <h1 style={{ fontSize: 20, fontWeight: 700, color: 'var(--tg-text)' }}>
            Entradas reales de caja
          </h1>
          <p style={{ fontSize: 13, color: 'var(--text-muted)' }}>{entradasData.date_formatted}</p>
        </div>

        <div className="card" style={{ marginBottom: 18 }}>
          <div className="card-title">Total dinero recibido</div>
          <div className="card-value" style={{ color: 'var(--color-green)', fontSize: 26 }}>
            {entradasData.formatted_total_recibido}
          </div>
          <div style={{ display: 'flex', gap: 16, marginTop: 8, fontSize: 13, color: 'var(--text-muted)' }}>
            <span>Por ventas: {entradasData.formatted_por_ventas}</span>
            <span>Por abonos: {entradasData.formatted_por_abonos}</span>
          </div>
        </div>

        <div>
          <h3 style={{ fontSize: 15, fontWeight: 600, color: 'var(--tg-text)', marginBottom: 10 }}>
            Movimientos ({entradasData.items.length})
          </h3>

          {entradasData.items.length === 0 ? (
            <p style={{ fontSize: 13, color: 'var(--text-muted)' }}>No se han registrado entradas de dinero hoy.</p>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {entradasData.items.map((m) => (
                <div
                  key={m.id}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    padding: '12px 14px',
                    backgroundColor: 'var(--card-bg)',
                    border: '1px solid #e5e7eb',
                    borderRadius: 10,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    <div
                      style={{
                        width: 32,
                        height: 32,
                        borderRadius: 8,
                        backgroundColor: '#dcfce7',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                      }}
                    >
                      <ArrowDownLeft size={18} color='var(--color-green)' />
                    </div>
                    <div>
                      <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--tg-text)' }}>
                        {m.concept}
                      </div>
                      <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                        {m.formatted_time} · {m.payment_method}
                      </div>
                    </div>
                  </div>

                  <div style={{ textAlign: 'right' }}>
                    <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--color-green)' }}>
                      +{m.formatted_amount}
                    </div>
                    <span className="badge badge-green" style={{ marginTop: 2 }}>
                      {m.tag}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    );
  }

  // Vista principal: Gastos y Caja
  return (
    <div style={{ padding: 16 }}>
      {onBackToMas && (
        <button
          onClick={onBackToMas}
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
            marginBottom: 12,
            padding: 0,
          }}
        >
          <ArrowLeft size={16} /> Volver a Más
        </button>
      )}

      <div style={{ marginBottom: 16 }}>
        <h1 style={{ fontSize: 20, fontWeight: 700, color: 'var(--tg-text)' }}>Gastos y Caja del día</h1>
        <p style={{ fontSize: 13, color: 'var(--text-muted)' }}>{data?.date_formatted}</p>
      </div>

      {loading ? (
        <LoadingSkeleton />
      ) : error ? (
        <ErrorView message={error} onRetry={loadData} />
      ) : !data ? null : (
        <div>
          {/* Bloque Dinero Recibido */}
          <div className="card" style={{ marginBottom: 14 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
              <div>
                <div className="card-title">Dinero recibido hoy</div>
                <div className="card-value" style={{ color: 'var(--color-green)', fontSize: 26 }}>
                  {data.dinero_recibido.formatted_total_recibido}
                </div>
              </div>
              <DollarSign size={24} color='var(--color-green)' />
            </div>

            <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid #f3f4f6', display: 'flex', flexDirection: 'column', gap: 4, fontSize: 13, color: 'var(--text-muted)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span>Entradas por ventas (contado):</span>
                <strong>{data.dinero_recibido.formatted_entradas_ventas}</strong>
              </div>
              <div style={{ display: 'flex', justifyContent: 'space-between' }}>
                <span>Entradas por abonos a fiados:</span>
                <strong style={{ color: 'var(--color-green)' }}>{data.dinero_recibido.formatted_entradas_abonos}</strong>
              </div>
            </div>

            <button
              onClick={handleOpenEntradas}
              style={{
                width: '100%',
                marginTop: 12,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: 6,
                padding: '8px 12px',
                backgroundColor: '#f0fdf4',
                border: '1px solid #bbf7d0',
                borderRadius: 8,
                color: 'var(--color-green)',
                fontSize: 13,
                fontWeight: 600,
                cursor: 'pointer',
              }}
            >
              <span>Ver detalle de entradas a caja</span>
              <ChevronRight size={16} />
            </button>
          </div>

          {/* Bloque Gastos Pagados */}
          <div className="card" style={{ marginBottom: 18 }}>
            <div className="card-title">Gastos pagados hoy</div>
            <div className="card-value" style={{ color: 'var(--color-red)', fontSize: 26 }}>
              {data.gastos_pagados.formatted_total_gastos}
            </div>
            <div style={{ display: 'flex', gap: 16, marginTop: 6, fontSize: 12, color: 'var(--text-muted)' }}>
              <span>Efectivo: ${data.gastos_pagados.gastos_efectivo.toLocaleString('es-CO')}</span>
              <span>Transferencia: ${data.gastos_pagados.gastos_transferencia.toLocaleString('es-CO')}</span>
            </div>
          </div>

          {/* Lista de gastos del día */}
          <div>
            <h3 style={{ fontSize: 15, fontWeight: 600, color: 'var(--tg-text)', marginBottom: 10 }}>
              Detalle de gastos ({data.gastos_pagados.items.length})
            </h3>

            {data.gastos_pagados.items.length === 0 ? (
              <p style={{ fontSize: 13, color: 'var(--text-muted)' }}>No se han registrado gastos hoy.</p>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {data.gastos_pagados.items.map((g) => (
                  <div
                    key={g.id}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      padding: '12px 14px',
                      backgroundColor: 'var(--card-bg)',
                      border: '1px solid #e5e7eb',
                      borderRadius: 10,
                    }}
                  >
                    <div>
                      <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--tg-text)' }}>
                        {g.concept}
                      </div>
                      <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                        {g.category} · {g.payment_method} · {g.formatted_time}
                      </div>
                      {g.description && (
                        <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 2 }}>
                          {g.description}
                        </div>
                      )}
                    </div>
                    <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--color-red)' }}>
                      -{g.formatted_amount}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

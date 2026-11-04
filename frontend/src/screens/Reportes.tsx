import React, { useEffect, useState } from 'react';
import { api, type ReportesData } from '../lib/api';
import { formatCOP } from '../lib/format';
import { LoadingSkeleton, ErrorView } from '../components/ui/Feedback';
import { AlertTriangle, TrendingUp, ArrowLeft } from 'lucide-react';

interface ReportesScreenProps {
  onBackToMas?: () => void;
}

export const ReportesScreen: React.FC<ReportesScreenProps> = ({ onBackToMas }) => {
  const [period, setPeriod] = useState<'hoy' | 'semana' | 'mes'>('hoy');
  const [data, setData] = useState<ReportesData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadReport = () => {
    setLoading(true);
    setError(null);
    api
      .getReportes(period)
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
    loadReport();
  }, [period]);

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

      <h1 style={{ fontSize: 20, fontWeight: 700, color: 'var(--tg-text)', marginBottom: 14 }}>
        Informes y métricas
      </h1>

      {/* Pestañas de periodo */}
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
          Últimos 7 días
        </button>
        <button
          className={`tab-pill ${period === 'mes' ? 'active' : ''}`}
          onClick={() => setPeriod('mes')}
        >
          Este mes
        </button>
      </div>

      {loading ? (
        <LoadingSkeleton />
      ) : error ? (
        <ErrorView message={error} onRetry={loadReport} />
      ) : !data ? null : (
        <div>
          {/* Subtítulo con fecha */}
          <p style={{ fontSize: 13, color: 'var(--text-muted)', marginBottom: 14 }}>
            {data.period_label}
          </p>

          {/* VISTA HOY */}
          {period === 'hoy' && data.cards && (
            <>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 16 }}>
                <div className="card">
                  <div className="card-title">Ventas del día</div>
                  <div className="card-value">{formatCOP(data.cards.ventas_del_dia)}</div>
                </div>
                <div className="card">
                  <div className="card-title">Dinero recibido</div>
                  <div className="card-value" style={{ color: 'var(--color-green)' }}>
                    {formatCOP(data.cards.dinero_recibido)}
                  </div>
                </div>
                <div className="card">
                  <div className="card-title">Gastos pagados</div>
                  <div className="card-value" style={{ color: 'var(--color-red)' }}>
                    {formatCOP(data.cards.gastos_pagados)}
                  </div>
                </div>
                <div className="card">
                  <div className="card-title">Fiados pendientes</div>
                  <div className="card-value" style={{ color: 'var(--color-blue)' }}>
                    {formatCOP(data.cards.fiados_pendientes)}
                  </div>
                </div>
              </div>

              {/* Top productos más vendidos */}
              <div style={{ marginBottom: 20 }}>
                <h3 style={{ fontSize: 15, fontWeight: 600, color: 'var(--tg-text)', marginBottom: 10, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <TrendingUp size={16} color='var(--tg-button, #2563eb)' /> Productos más vendidos hoy
                </h3>
                {data.top_products && data.top_products.length > 0 ? (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    {data.top_products.map((p, idx) => (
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
                            {idx + 1}. {p.name}
                          </div>
                          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                            {p.quantity} unidades vendidas
                          </div>
                        </div>
                        <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--tg-text)' }}>
                          {p.formatted_total}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p style={{ fontSize: 13, color: 'var(--text-muted)' }}>Aún no hay ventas confirmadas hoy.</p>
                )}
              </div>

              {/* Alerta de reposición */}
              {data.stock_alert?.has_alert && (
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    backgroundColor: 'var(--alert-box-bg)',
                    border: '1px solid #fde68a',
                    borderRadius: 10,
                    padding: 12,
                    fontSize: 13,
                    color: 'var(--alert-box-text)',
                  }}
                >
                  <AlertTriangle size={18} color='var(--color-amber)' style={{ flexShrink: 0 }} />
                  <span>{data.stock_alert.message}</span>
                </div>
              )}
            </>
          )}

          {/* VISTA SEMANA (Gráfico de barras diario) */}
          {period === 'semana' && (
            <>
              {/* Gráfico con barras */}
              <div className="card" style={{ marginBottom: 16 }}>
                <div className="card-title" style={{ marginBottom: 12 }}>
                  Ventas diarias (Últimos 7 días)
                </div>
                {data.daily_sales && (
                  <div
                    style={{
                      display: 'flex',
                      alignItems: 'flex-end',
                      justifyContent: 'space-between',
                      height: 140,
                      paddingTop: 10,
                      gap: 6,
                    }}
                  >
                    {(() => {
                      const maxVal = Math.max(...data.daily_sales.map((b) => b.total), 1);
                      return data.daily_sales.map((bar, idx) => {
                        const heightPct = Math.max(8, Math.round((bar.total / maxVal) * 100));
                        return (
                          <div
                            key={idx}
                            style={{
                              flex: 1,
                              display: 'flex',
                              flexDirection: 'column',
                              alignItems: 'center',
                              height: '100%',
                              justifyContent: 'flex-end',
                            }}
                          >
                            <span style={{ fontSize: 10, fontWeight: 600, color: 'var(--text-muted)', marginBottom: 4 }}>
                              {bar.total > 0 ? `${Math.round(bar.total / 1000)}k` : '0'}
                            </span>
                            <div
                              style={{
                                width: '100%',
                                maxWidth: 32,
                                height: `${heightPct}%`,
                                backgroundColor: bar.total > 0 ? 'var(--tg-button, #2563eb)' : 'var(--card-border)',
                                borderRadius: '4px 4px 0 0',
                                transition: 'height 0.3s ease',
                              }}
                            />
                            <span style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 6 }}>
                              {bar.day_name}
                            </span>
                            <span style={{ fontSize: 10, color: 'var(--text-muted)' }}>
                              {bar.day_number}
                            </span>
                          </div>
                        );
                      });
                    })()}
                  </div>
                )}
              </div>

              {/* Totales consolidados de la semana */}
              {data.period_totals && (
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                  <div className="card">
                    <div className="card-title">Total vendido</div>
                    <div className="card-value">{formatCOP(data.period_totals.vendido)}</div>
                  </div>
                  <div className="card">
                    <div className="card-title">Dinero recibido</div>
                    <div className="card-value" style={{ color: 'var(--color-green)' }}>
                      {formatCOP(data.period_totals.dinero_recibido)}
                    </div>
                  </div>
                  <div className="card">
                    <div className="card-title">Gastos pagados</div>
                    <div className="card-value" style={{ color: 'var(--color-red)' }}>
                      {formatCOP(data.period_totals.gastos_pagados)}
                    </div>
                  </div>
                  <div className="card">
                    <div className="card-title">Fiados pendientes</div>
                    <div className="card-value" style={{ color: 'var(--color-blue)' }}>
                      {formatCOP(data.period_totals.fiados_pendientes_actual)}
                    </div>
                  </div>
                </div>
              )}
            </>
          )}

          {/* VISTA MES */}
          {period === 'mes' && data.period_totals && (
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
              <div className="card">
                <div className="card-title">Total vendido</div>
                <div className="card-value">{formatCOP(data.period_totals.vendido)}</div>
              </div>
              <div className="card">
                <div className="card-title">Dinero recibido</div>
                <div className="card-value" style={{ color: 'var(--color-green)' }}>
                  {formatCOP(data.period_totals.dinero_recibido)}
                </div>
              </div>
              <div className="card">
                <div className="card-title">Gastos pagados</div>
                <div className="card-value" style={{ color: 'var(--color-red)' }}>
                  {formatCOP(data.period_totals.gastos_pagados)}
                </div>
              </div>
              <div className="card">
                <div className="card-title">Fiados pendientes</div>
                <div className="card-value" style={{ color: 'var(--color-blue)' }}>
                  {formatCOP(data.period_totals.fiados_pendientes_actual)}
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

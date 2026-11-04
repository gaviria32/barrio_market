import React, { useEffect, useState } from 'react';
import { api, type InicioData } from '../lib/api';
import { formatCOP } from '../lib/format';
import { LoadingSkeleton, ErrorView } from '../components/ui/Feedback';
import { AlertTriangle, ChevronRight, Info } from 'lucide-react';
import type { TabKey } from '../components/Layout';

interface InicioScreenProps {
  onNavigateTab: (tab: TabKey) => void;
}

export const InicioScreen: React.FC<InicioScreenProps> = ({ onNavigateTab }) => {
  const [data, setData] = useState<InicioData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadData = () => {
    setLoading(true);
    setError(null);
    api
      .getInicio()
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

  if (loading) return <LoadingSkeleton />;
  if (error || !data) return <ErrorView message={error || undefined} onRetry={loadData} isAuthError={error === 'AUTH_EXPIRED'} />;

  return (
    <div style={{ padding: '16px 16px 24px 16px' }}>
      {/* Saludo y Fecha */}
      <div style={{ marginBottom: 18 }}>
        <h1 style={{ fontSize: 20, fontWeight: 700, color: 'var(--tg-text)' }}>
          Hola, {data.greeting_name}
        </h1>
        <p style={{ fontSize: 13, color: 'var(--text-muted)', textTransform: 'capitalize' }}>
          {data.date_formatted} · {data.store_name}
        </p>
      </div>

      {/* Grid de 4 tarjetas principales */}
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginBottom: 16 }}>
        <div className="card" onClick={() => onNavigateTab('ventas')} style={{ cursor: 'pointer' }}>
          <div className="card-title">Ventas del día</div>
          <div className="card-value">{formatCOP(data.ventas_del_dia)}</div>
        </div>

        <div className="card" onClick={() => onNavigateTab('mas')} style={{ cursor: 'pointer' }}>
          <div className="card-title">Dinero recibido</div>
          <div className="card-value" style={{ color: 'var(--color-green)' }}>
            {formatCOP(data.dinero_recibido)}
          </div>
        </div>

        <div className="card" onClick={() => onNavigateTab('mas')} style={{ cursor: 'pointer' }}>
          <div className="card-title">Gastos pagados</div>
          <div className="card-value" style={{ color: 'var(--color-red)' }}>
            {formatCOP(data.gastos_pagados)}
          </div>
        </div>

        <div className="card" onClick={() => onNavigateTab('fiados')} style={{ cursor: 'pointer' }}>
          <div className="card-title">Fiados pendientes</div>
          <div className="card-value" style={{ color: 'var(--color-blue)' }}>
            {formatCOP(data.fiados_pendientes)}
          </div>
        </div>
      </div>

      {/* Nota azul explicativa de abonos recibidos */}
      <div
        style={{
          display: 'flex',
          alignItems: 'flex-start',
          gap: 10,
          backgroundColor: 'var(--info-box-bg)',
          border: '1px solid #bfdbfe',
          borderRadius: 10,
          padding: '12px 14px',
          marginBottom: 16,
        }}
      >
        <Info size={18} color='var(--tg-button, #2563eb)' style={{ flexShrink: 0, marginTop: 1 }} />
        <p style={{ fontSize: 13, color: 'var(--info-box-text)', lineHeight: 1.4 }}>
          {data.abonos_del_dia > 0
            ? `Hoy recibió ${formatCOP(data.abonos_del_dia)} en abonos a fiados anteriores. Ya están sumados en "Dinero recibido".`
            : 'En "Dinero recibido" se cuenta únicamente lo cobrado hoy de contado o por abonos a deudas.'}
        </p>
      </div>

      {/* Alerta de stock bajo o agotado */}
      {data.stock_alert.has_alert && (
        <div
          onClick={() => onNavigateTab('inventario')}
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            backgroundColor: 'var(--alert-box-bg)',
            border: '1px solid #fde68a',
            borderRadius: 10,
            padding: '12px 14px',
            marginBottom: 20,
            cursor: 'pointer',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <AlertTriangle size={18} color='var(--color-amber)' style={{ flexShrink: 0 }} />
            <span style={{ fontSize: 13, fontWeight: 500, color: 'var(--alert-box-text)' }}>
              {data.stock_alert.message}
            </span>
          </div>
          <ChevronRight size={18} color='var(--alert-box-text)' />
        </div>
      )}

      {/* Accesos rápidos */}
      <div style={{ marginBottom: 24 }}>
        <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--tg-text)', marginBottom: 10 }}>
          Accesos del día
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          <button
            onClick={() => onNavigateTab('ventas')}
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '14px 16px',
              backgroundColor: 'var(--card-bg)',
              border: '1px solid #e5e7eb',
              borderRadius: 10,
              fontSize: 14,
              fontWeight: 500,
              color: 'var(--tg-text)',
              cursor: 'pointer',
            }}
          >
            <span>Ver detalle de ventas de hoy</span>
            <ChevronRight size={18} color='var(--text-muted)' />
          </button>

          <button
            onClick={() => onNavigateTab('fiados')}
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '14px 16px',
              backgroundColor: 'var(--card-bg)',
              border: '1px solid #e5e7eb',
              borderRadius: 10,
              fontSize: 14,
              fontWeight: 500,
              color: 'var(--tg-text)',
              cursor: 'pointer',
            }}
          >
            <span>Clientes con fiados pendientes</span>
            <ChevronRight size={18} color='var(--text-muted)' />
          </button>
        </div>
      </div>

      {/* Nota de pie */}
      <div style={{ textAlign: 'center', fontSize: 12, color: 'var(--text-muted)', marginTop: 12 }}>
        Para registrar ventas, abonos o gastos, use los comandos en el chat del bot.
      </div>
    </div>
  );
};

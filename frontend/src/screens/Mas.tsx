import React, { useState } from 'react';
import { BarChart3, Receipt, ChevronRight } from 'lucide-react';
import { ReportesScreen } from './Reportes';
import { GastosCajaScreen } from './GastosCaja';

export const MasScreen: React.FC = () => {
  const [subView, setSubView] = useState<'menu' | 'reportes' | 'gastos'>('menu');

  if (subView === 'reportes') {
    return <ReportesScreen onBackToMas={() => setSubView('menu')} />;
  }

  if (subView === 'gastos') {
    return <GastosCajaScreen onBackToMas={() => setSubView('menu')} />;
  }

  return (
    <div style={{ padding: 16 }}>
      <h1 style={{ fontSize: 20, fontWeight: 700, color: 'var(--tg-text)', marginBottom: 16 }}>
        Más opciones
      </h1>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
        <div
          onClick={() => setSubView('reportes')}
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '16px',
            backgroundColor: 'var(--card-bg)',
            border: '1px solid #e5e7eb',
            borderRadius: 12,
            cursor: 'pointer',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <div
              style={{
                width: 40,
                height: 40,
                borderRadius: 10,
                backgroundColor: 'var(--info-box-bg)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <BarChart3 size={22} color='var(--tg-button, #2563eb)' />
            </div>
            <div>
              <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--tg-text)' }}>
                Reportes y métricas
              </div>
              <div style={{ fontSize: 13, color: 'var(--text-muted)' }}>
                Ventas de la semana, productos top y tendencias
              </div>
            </div>
          </div>
          <ChevronRight size={20} color='var(--text-muted)' />
        </div>

        <div
          onClick={() => setSubView('gastos')}
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '16px',
            backgroundColor: 'var(--card-bg)',
            border: '1px solid #e5e7eb',
            borderRadius: 12,
            cursor: 'pointer',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            <div
              style={{
                width: 40,
                height: 40,
                borderRadius: 10,
                backgroundColor: '#fef2f2',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <Receipt size={22} color='var(--color-red)' />
            </div>
            <div>
              <div style={{ fontSize: 16, fontWeight: 600, color: 'var(--tg-text)' }}>
                Gastos y Caja
              </div>
              <div style={{ fontSize: 13, color: 'var(--text-muted)' }}>
                Dinero recibido hoy, abonos y egresos registrados
              </div>
            </div>
          </div>
          <ChevronRight size={20} color='var(--text-muted)' />
        </div>
      </div>

      <div style={{ marginTop: 32, padding: 16, backgroundColor: 'var(--app-secondary-bg)', borderRadius: 10, border: '1px solid #e5e7eb', fontSize: 13, color: 'var(--text-muted)', textAlign: 'center' }}>
        <strong>BarrioMarket v1.0 (MVP)</strong>
        <p style={{ marginTop: 4 }}>
          Sistema de gestión para tiendas de barrio de Colombia.
        </p>
      </div>
    </div>
  );
};

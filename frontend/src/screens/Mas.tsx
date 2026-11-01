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
      <h1 style={{ fontSize: 20, fontWeight: 700, color: '#111827', marginBottom: 16 }}>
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
            backgroundColor: '#ffffff',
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
                backgroundColor: '#eff6ff',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <BarChart3 size={22} color="#2563eb" />
            </div>
            <div>
              <div style={{ fontSize: 16, fontWeight: 600, color: '#111827' }}>
                Reportes y métricas
              </div>
              <div style={{ fontSize: 13, color: '#6b7280' }}>
                Ventas de la semana, productos top y tendencias
              </div>
            </div>
          </div>
          <ChevronRight size={20} color="#9ca3af" />
        </div>

        <div
          onClick={() => setSubView('gastos')}
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            padding: '16px',
            backgroundColor: '#ffffff',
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
              <Receipt size={22} color="#b91c1c" />
            </div>
            <div>
              <div style={{ fontSize: 16, fontWeight: 600, color: '#111827' }}>
                Gastos y Caja
              </div>
              <div style={{ fontSize: 13, color: '#6b7280' }}>
                Dinero recibido hoy, abonos y egresos registrados
              </div>
            </div>
          </div>
          <ChevronRight size={20} color="#9ca3af" />
        </div>
      </div>

      <div style={{ marginTop: 32, padding: 16, backgroundColor: '#f9fafb', borderRadius: 10, border: '1px solid #e5e7eb', fontSize: 13, color: '#6b7280', textAlign: 'center' }}>
        <strong>BarrioMarket v1.0 (MVP)</strong>
        <p style={{ marginTop: 4 }}>
          Sistema de gestión para tiendas de barrio de Colombia.
        </p>
      </div>
    </div>
  );
};

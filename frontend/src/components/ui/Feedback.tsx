import React from 'react';
import { AlertCircle, RefreshCw } from 'lucide-react';

interface ErrorViewProps {
  message?: string;
  onRetry?: () => void;
  isAuthError?: boolean;
}

export const ErrorView: React.FC<ErrorViewProps> = ({ message, onRetry, isAuthError }) => {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: '60vh', padding: 24, textAlign: 'center' }}>
      <AlertCircle size={48} color={isAuthError ? '#f59e0b' : '#ef4444'} style={{ marginBottom: 16 }} />
      <h2 style={{ fontSize: 18, fontWeight: 700, color: 'var(--tg-text)', marginBottom: 8 }}>
        {isAuthError ? 'Sesión no disponible' : 'Ocurrió un problema'}
      </h2>
      <p style={{ fontSize: 14, color: 'var(--text-muted)', marginBottom: 20, maxWidth: 300 }}>
        {isAuthError
          ? 'Por favor cierre este panel y vuelva a abrirlo desde el menú del bot en Telegram.'
          : message || 'No pudimos cargar la información en este momento.'}
      </p>
      {onRetry && !isAuthError && (
        <button
          onClick={onRetry}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            backgroundColor: 'var(--tg-button, #2563eb)',
            color: 'var(--card-bg)',
            border: 'none',
            borderRadius: 8,
            padding: '10px 20px',
            fontSize: 14,
            fontWeight: 600,
            cursor: 'pointer',
          }}
        >
          <RefreshCw size={16} /> Reintentar
        </button>
      )}
    </div>
  );
};

export const LoadingSkeleton: React.FC = () => {
  return (
    <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div className="skeleton" style={{ height: 32, width: '60%' }} />
      <div className="skeleton" style={{ height: 18, width: '40%' }} />
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginTop: 8 }}>
        <div className="skeleton" style={{ height: 86 }} />
        <div className="skeleton" style={{ height: 86 }} />
        <div className="skeleton" style={{ height: 86 }} />
        <div className="skeleton" style={{ height: 86 }} />
      </div>
      <div className="skeleton" style={{ height: 120, marginTop: 12 }} />
      <div className="skeleton" style={{ height: 160 }} />
    </div>
  );
};

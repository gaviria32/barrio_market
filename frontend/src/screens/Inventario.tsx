import React, { useEffect, useState } from 'react';
import { api, type InventarioData, type ProductItem, type ProductDetailData } from '../lib/api';
import { LoadingSkeleton, ErrorView } from '../components/ui/Feedback';
import { getTelegramWebApp } from '../lib/telegram';
import { Search, ChevronRight, AlertTriangle, ArrowLeft } from 'lucide-react';

interface InventarioScreenProps {
  // Sin props
}

export const InventarioScreen: React.FC<InventarioScreenProps> = () => {
  const [data, setData] = useState<InventarioData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Filtros
  const [search, setSearch] = useState('');
  const [selectedCategory, setSelectedCategory] = useState('');
  const [selectedStatus, setSelectedStatus] = useState('');

  // Vista de detalle
  const [selectedProductId, setSelectedProductId] = useState<number | null>(null);
  const [detailData, setDetailData] = useState<ProductDetailData | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const loadProducts = () => {
    setLoading(true);
    setError(null);
    api
      .getInventario(search || undefined, selectedCategory || undefined, selectedStatus || undefined)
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
    loadProducts();
  }, [selectedCategory, selectedStatus]);

  // Manejar el botón Atrás nativo de Telegram
  useEffect(() => {
    const tg = getTelegramWebApp();
    if (!tg) return;

    if (selectedProductId !== null) {
      tg.BackButton.show();
      const handleBack = () => {
        setSelectedProductId(null);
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
  }, [selectedProductId]);

  const handleOpenDetail = (product: ProductItem) => {
    setSelectedProductId(product.id);
    setDetailLoading(true);
    api
      .getInventarioDetail(product.id)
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
    setSelectedProductId(null);
    setDetailData(null);
  };

  // Renderizar detalle de producto
  if (selectedProductId !== null) {
    if (detailLoading) return <LoadingSkeleton />;
    if (!detailData) return <ErrorView message="No se pudo cargar el detalle del producto" onRetry={() => setSelectedProductId(null)} />;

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
          <ArrowLeft size={16} /> Volver al inventario
        </button>

        <div style={{ marginBottom: 20 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4 }}>
            <span className={`badge badge-${detailData.status === 'agotado' ? 'red' : detailData.status === 'bajo' ? 'amber' : 'green'}`}>
              {detailData.display_status}
            </span>
            <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>{detailData.category}</span>
          </div>
          <h1 style={{ fontSize: 22, fontWeight: 700, color: 'var(--tg-text)' }}>{detailData.name}</h1>
          <p style={{ fontSize: 14, color: 'var(--text-muted)' }}>Presentación: {detailData.presentation}</p>
        </div>

        {/* Alerta de reposición si aplica */}
        {detailData.reponer_msg && (
          <div
            style={{
              display: 'flex',
              alignItems: 'flex-start',
              gap: 10,
              backgroundColor: 'var(--alert-box-bg)',
              border: '1px solid #fde68a',
              borderRadius: 10,
              padding: 14,
              marginBottom: 18,
            }}
          >
            <AlertTriangle size={18} color='var(--color-amber)' style={{ flexShrink: 0, marginTop: 2 }} />
            <span style={{ fontSize: 13, color: 'var(--alert-box-text)', lineHeight: 1.4 }}>
              {detailData.reponer_msg}
            </span>
          </div>
        )}

        {/* Datos clave */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, marginBottom: 20 }}>
          <div className="card">
            <div className="card-title">Existencias actuales</div>
            <div className="card-value" style={{ color: detailData.current_stock === 0 ? 'var(--color-red)' : 'var(--tg-text)' }}>
              {detailData.current_stock}
            </div>
            <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 4 }}>
              Mínimo definido: {detailData.min_stock}
            </div>
          </div>

          <div className="card">
            <div className="card-title">Precio de venta</div>
            <div className="card-value" style={{ color: 'var(--color-green)' }}>
              {detailData.formatted_price}
            </div>
            <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 4 }}>
              Costo: {detailData.formatted_cost}
            </div>
          </div>
        </div>

        <div style={{ backgroundColor: 'var(--app-secondary-bg)', border: '1px solid #e5e7eb', borderRadius: 10, padding: 14, fontSize: 13, color: 'var(--text-muted)' }}>
          Para registrar entradas de mercancía o ajustes de inventario de este producto, use el bot de Telegram con la opción <strong>Inventario 📦</strong>.
        </div>
      </div>
    );
  }

  return (
    <div style={{ padding: 16 }}>
      <h1 style={{ fontSize: 20, fontWeight: 700, color: 'var(--tg-text)', marginBottom: 14 }}>
        Inventario ({data?.total_count || 0})
      </h1>

      {/* Buscador */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          loadProducts();
        }}
        style={{ position: 'relative', marginBottom: 12 }}
      >
        <Search
          size={18}
          color='var(--text-muted)'
          style={{ position: 'absolute', left: 12, top: 12 }}
        />
        <input
          type="text"
          className="input-search"
          placeholder="Buscar producto..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </form>

      {/* Filtros de Categoría y Estado */}
      <div style={{ display: 'flex', gap: 8, marginBottom: 16 }}>
        <select
          className="select-filter"
          style={{ flex: 1 }}
          value={selectedCategory}
          onChange={(e) => setSelectedCategory(e.target.value)}
        >
          <option value="">Todas las categorías</option>
          {data?.categories.map((cat) => (
            <option key={cat} value={cat}>
              {cat}
            </option>
          ))}
        </select>

        <select
          className="select-filter"
          style={{ width: 130 }}
          value={selectedStatus}
          onChange={(e) => setSelectedStatus(e.target.value)}
        >
          <option value="">Todo estado</option>
          <option value="bajo">Stock bajo</option>
          <option value="agotado">Agotados</option>
          <option value="normal">Normal</option>
        </select>
      </div>

      {/* Listado */}
      {loading ? (
        <LoadingSkeleton />
      ) : error ? (
        <ErrorView message={error} onRetry={loadProducts} />
      ) : data?.products.length === 0 ? (
        <div style={{ textAlign: 'center', padding: '40px 16px', color: 'var(--text-muted)' }}>
          No se encontraron productos con los filtros seleccionados.
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {data?.products.map((p) => {
            const badgeType = p.status === 'agotado' ? 'red' : p.status === 'bajo' ? 'amber' : 'green';
            return (
              <div
                key={p.id}
                onClick={() => handleOpenDetail(p)}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: '12px 14px',
                  backgroundColor: 'var(--card-bg)',
                  border: '1px solid #e5e7eb',
                  borderRadius: 10,
                  cursor: 'pointer',
                }}
              >
                <div style={{ flex: 1, minWidth: 0, paddingRight: 8 }}>
                  <div style={{ fontSize: 15, fontWeight: 600, color: 'var(--tg-text)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {p.name}
                  </div>
                  <div style={{ fontSize: 13, color: 'var(--text-muted)', marginTop: 2 }}>
                    {p.presentation} · <span style={{ fontWeight: 600, color: 'var(--tg-text)' }}>{p.formatted_price}</span>
                  </div>
                </div>

                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <div style={{ textAlign: 'right' }}>
                    <div style={{ fontSize: 14, fontWeight: 700, color: p.current_stock === 0 ? 'var(--color-red)' : 'var(--tg-text)' }}>
                      {p.current_stock} und
                    </div>
                    <span className={`badge badge-${badgeType}`} style={{ marginTop: 2 }}>
                      {p.display_status}
                    </span>
                  </div>
                  <ChevronRight size={18} color='var(--text-muted)' />
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

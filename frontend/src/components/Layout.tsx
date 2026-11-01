import React from 'react';
import { Home, Package, ShoppingBag, BookOpen, Menu } from 'lucide-react';

export type TabKey = 'inicio' | 'inventario' | 'ventas' | 'fiados' | 'mas';

interface LayoutProps {
  activeTab: TabKey;
  onTabChange: (tab: TabKey) => void;
  children: React.ReactNode;
}

export const Layout: React.FC<LayoutProps> = ({ activeTab, onTabChange, children }) => {
  return (
    <div className="app-container">
      <main style={{ flex: 1 }}>{children}</main>

      <nav className="bottom-nav">
        <button
          className={`nav-tab ${activeTab === 'inicio' ? 'active' : ''}`}
          onClick={() => onTabChange('inicio')}
        >
          <Home />
          <span>Inicio</span>
        </button>

        <button
          className={`nav-tab ${activeTab === 'inventario' ? 'active' : ''}`}
          onClick={() => onTabChange('inventario')}
        >
          <Package />
          <span>Inventario</span>
        </button>

        <button
          className={`nav-tab ${activeTab === 'ventas' ? 'active' : ''}`}
          onClick={() => onTabChange('ventas')}
        >
          <ShoppingBag />
          <span>Ventas</span>
        </button>

        <button
          className={`nav-tab ${activeTab === 'fiados' ? 'active' : ''}`}
          onClick={() => onTabChange('fiados')}
        >
          <BookOpen />
          <span>Fiados</span>
        </button>

        <button
          className={`nav-tab ${activeTab === 'mas' ? 'active' : ''}`}
          onClick={() => onTabChange('mas')}
        >
          <Menu />
          <span>Más</span>
        </button>
      </nav>
    </div>
  );
};

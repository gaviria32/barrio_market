import { useEffect, useState } from 'react';
import { Layout, type TabKey } from './components/Layout';
import { InicioScreen } from './screens/Inicio';
import { InventarioScreen } from './screens/Inventario';
import { VentasScreen } from './screens/Ventas';
import { FiadosScreen } from './screens/Fiados';
import { MasScreen } from './screens/Mas';
import { getTelegramWebApp, isRunningInTelegram } from './lib/telegram';
import { Send } from 'lucide-react';

export function App() {
  const [activeTab, setActiveTab] = useState<TabKey>('inicio');
  const [inTelegram, setInTelegram] = useState(true);

  useEffect(() => {
    const tg = getTelegramWebApp();
    if (tg) {
      tg.ready();
      tg.expand();
    }
    setInTelegram(isRunningInTelegram());
  }, []);

  if (!inTelegram) {
    return (
      <div
        style={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          minHeight: '100vh',
          padding: 24,
          textAlign: 'center',
          backgroundColor: '#f3f4f6',
          fontFamily: 'sans-serif',
        }}
      >
        <div
          style={{
            width: 64,
            height: 64,
            borderRadius: '50%',
            backgroundColor: '#2563eb',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            marginBottom: 20,
          }}
        >
          <Send size={32} color="#ffffff" style={{ marginLeft: -2 }} />
        </div>
        <h1 style={{ fontSize: 20, fontWeight: 700, color: '#111827', marginBottom: 8 }}>
          Abrir desde Telegram
        </h1>
        <p style={{ fontSize: 14, color: '#6b7280', maxWidth: 320, lineHeight: 1.5 }}>
          Este panel visual de <strong>BarrioMarket</strong> está diseñado exclusivamente para ejecutarse dentro de Telegram.
        </p>
        <p style={{ fontSize: 13, color: '#9ca3af', marginTop: 12 }}>
          Por favor inicie una conversación con el bot de su tienda y presione el botón <em>Abrir panel visual</em>.
        </p>
      </div>
    );
  }

  return (
    <Layout activeTab={activeTab} onTabChange={setActiveTab}>
      {activeTab === 'inicio' && <InicioScreen onNavigateTab={setActiveTab} />}
      {activeTab === 'inventario' && <InventarioScreen />}
      {activeTab === 'ventas' && <VentasScreen />}
      {activeTab === 'fiados' && <FiadosScreen />}
      {activeTab === 'mas' && <MasScreen />}
    </Layout>
  );
}

export default App;

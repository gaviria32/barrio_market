import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import { getTelegramWebApp } from './lib/telegram'

// Sincronizar tema oscuro con Telegram WebApp
const tg = getTelegramWebApp();
if (tg) {
  const syncTheme = () => {
    const isDark = tg.colorScheme === 'dark';
    if (isDark) {
      document.documentElement.classList.add('dark');
    } else {
      document.documentElement.classList.remove('dark');
    }
    try {
      tg.setHeaderColor?.(isDark ? '#17212b' : '#ffffff');
      tg.setBackgroundColor?.(isDark ? '#0e1621' : '#f3f4f6');
    } catch {
      // Ignorar si el cliente no soporta cambio dinámico de color
    }
  };

  syncTheme();
  tg.onEvent?.('themeChanged', syncTheme);
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

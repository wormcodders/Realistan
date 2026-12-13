/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        studio: {
          bg: "#0B0F19",
          card: "#121826",
          cardBorder: "#1E293B",
          accent: "#06B6D4", // cyan
          accentHover: "#0891B2",
          gold: "#F59E0B",
          emerald: "#10B981",
          rose: "#F43F5E",
          subtle: "#94A3B8"
        }
      }
    },
  },
  plugins: [],
}

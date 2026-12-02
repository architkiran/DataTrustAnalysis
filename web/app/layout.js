import "./globals.css";

export const metadata = {
  title: "Data Trust Layer",
  description: "Live demo: data quality incidents, blast radius and controlled fault injection on real public financial data.",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

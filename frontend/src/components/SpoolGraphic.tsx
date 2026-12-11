import React from "react";

interface SpoolGraphicProps {
  color: string;
  size?: number;
  dimmed?: boolean;
}

/** Crisp 3D-inspired SVG filament spool graphic rendered in the exact filament color. */
export const SpoolGraphic: React.FC<SpoolGraphicProps> = ({ color, size = 54, dimmed = false }) => {
  const safeColor = color || "#64748B";
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={dimmed ? "opacity-40" : ""}
    >
      {/* Back flange */}
      <ellipse cx="38" cy="32" rx="14" ry="24" fill="#1F2937" stroke="#334155" strokeWidth="1.5" />
      {/* Filament body */}
      <path
        d="M24 12 C33 12 42 12 42 12 C48 16 48 48 42 52 C42 52 33 52 24 52 Z"
        fill={safeColor}
        opacity="0.92"
      />
      {/* Subtle filament winding ribs */}
      <path d="M27 14 C31 20 31 44 27 50" stroke="#000000" strokeOpacity="0.18" strokeWidth="1.5" />
      <path d="M32 13 C36 20 36 44 32 51" stroke="#000000" strokeOpacity="0.16" strokeWidth="1.5" />
      <path d="M37 13 C41 20 41 44 37 51" stroke="#FFFFFF" strokeOpacity="0.14" strokeWidth="1.2" />
      {/* Front flange */}
      <ellipse cx="24" cy="32" rx="14" ry="24" fill="#27303F" stroke="#475569" strokeWidth="1.6" />
      {/* Inner hub ring */}
      <ellipse cx="24" cy="32" rx="6.5" ry="11" fill="#0D1117" stroke="#475569" strokeWidth="1.2" />
      {/* Flange spoke highlights */}
      <ellipse cx="24" cy="32" rx="10.5" ry="18" stroke="#64748B" strokeOpacity="0.25" strokeWidth="1" strokeDasharray="4 4" />
    </svg>
  );
};

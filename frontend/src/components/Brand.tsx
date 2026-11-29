/** The Tik mark: the letter ת on a folder tab, because a תיק is a folder. */
export function Brand({ subtitle }: { subtitle?: string }) {
  return (
    <div className="brand">
      <span className="brand__mark" aria-hidden="true">
        <svg width="38" height="34" viewBox="0 0 38 34">
          <path d="M2 8a3 3 0 0 1 3-3h9l3 3h16a3 3 0 0 1 3 3v18a3 3 0 0 1-3 3H5a3 3 0 0 1-3-3z" fill="currentColor" />
          <text x="19" y="26" textAnchor="middle" fontSize="17" fontWeight="700" fill="#fff" fontFamily="Heebo, sans-serif">ת</text>
        </svg>
      </span>
      <span className="brand__text">
        <b>תיק</b>
        {subtitle && <small>{subtitle}</small>}
      </span>
    </div>
  );
}

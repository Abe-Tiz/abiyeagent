type Props = {
  size?: number;
  className?: string;
};

export default function BrandMark({ size = 24, className = "" }: Props) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <path
        d="M16 2.5L18.9 13.1L29.5 16L18.9 18.9L16 29.5L13.1 18.9L2.5 16L13.1 13.1L16 2.5Z"
        fill="var(--accent)"
      />
    </svg>
  );
}

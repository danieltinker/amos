/** A file name, e-mail address or phone number: always left-to-right and isolated from the Hebrew around it. */
export function FileName({ children, className }: { children: string; className?: string }) {
  return <bdi dir="ltr" className={'filename' + (className ? ' ' + className : '')}>{children}</bdi>;
}

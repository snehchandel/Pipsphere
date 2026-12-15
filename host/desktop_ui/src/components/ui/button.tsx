import { Slot } from "@radix-ui/react-slot";
import { cva } from "class-variance-authority";
import type { VariantProps } from "class-variance-authority";
import type { ButtonHTMLAttributes } from "react";
import { cn } from "../../lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-[10px] text-sm font-semibold " +
    "disabled:pointer-events-none disabled:opacity-45 cursor-pointer select-none [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        // primary = the one main action of a view (BRAND.md §2): solid accent
        primary: "bg-accent text-on-accent hover:bg-accent-hover",
        accent: "bg-accent text-on-accent hover:bg-accent-hover",
        // the second most likely action beside a primary one: an ink outline, as clear as the solid button but quieter
        secondary: "border-2 border-ink bg-surface text-ink hover:bg-paper-2",
        outline: "border border-line-strong bg-surface text-ink-3 hover:bg-paper-2",
        ghost: "text-ink-2 hover:bg-paper-2",
        // quiet pastel side doors on the Focus timer: a calm green for a break, a soft blue for more time. Tinted
        // enough to find, never louder than the main action.
        rest: "border border-ok-line bg-ok-soft text-ok hover:brightness-[0.97]",
        more: "border border-event-line bg-event-soft text-event hover:brightness-[0.97]",
        danger: "border border-line-strong bg-transparent text-danger hover:bg-danger-soft",
      },
      size: { sm: "h-8 px-3 text-xs", md: "h-10 px-4", lg: "h-12 px-6 text-base", icon: "h-9 w-9" },
    },
    defaultVariants: { variant: "outline", size: "md" },
  },
);

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

export function Button({ className, variant, size, asChild, type, ...props }: ButtonProps) {
  const Comp = asChild ? Slot : "button";
  return <Comp className={cn(buttonVariants({ variant, size }), className)} type={asChild ? undefined : (type ?? "button")}
    {...props} />;
}

import { Slot } from "@radix-ui/react-slot";
import { cva } from "class-variance-authority";
import type { VariantProps } from "class-variance-authority";
import type { Ref, ButtonHTMLAttributes } from "react";
import { cn } from "../../lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-control text-sm font-semibold transition-colors " +
    "disabled:pointer-events-none disabled:opacity-45 cursor-pointer select-none [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        // primary = the ONE main action of a view (DESIGN v3 §4.7 G1): the action gradient. Never two in one view.
        primary: "bg-grad-action shadow-[inset_0_1px_0_rgb(255_255_255/0.12)] disabled:opacity-100",
        // secondary = the next most likely action: a quiet tinted fill
        secondary: "bg-accent-soft text-ink hover:bg-paper-2 hover:text-ink",
        accent: "bg-accent-soft text-ink hover:bg-paper-2",
        // outline = a 1 px hairline, for a choice that sits beside others
        outline: "border border-line bg-surface text-ink-3 hover:bg-paper-2",
        ghost: "text-ink-2 hover:bg-paper-2 hover:text-ink",
        // quiet pastel side doors on the Focus timer: a calm green for a break, a soft blue for more time
        rest: "border border-ok-line bg-ok-soft text-ok hover:brightness-[0.97]",
        more: "border border-event-line bg-event-soft text-event hover:brightness-[0.97]",
        danger: "border border-line bg-transparent text-danger hover:bg-danger-soft",
      },
      size: { sm: "h-7 px-2.5 text-xs", md: "h-8 px-3", lg: "h-10 px-4 text-base", icon: "h-7 w-7" },
    },
    defaultVariants: { variant: "outline", size: "md" },
  },
);

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof buttonVariants> {
  asChild?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

export function Button({ className, variant, size, asChild, type, ...props }: ButtonProps) {
  const Comp = asChild ? Slot : "button";
  return <Comp className={cn(buttonVariants({ variant, size }), className)} type={asChild ? undefined : (type ?? "button")}
    {...props} />;
}

import { RowActionsMenu, type RowActionItem } from "@/components/app/RowActionsMenu";

export type SettingsActionItem = RowActionItem;

type SettingsActionsMenuProps = {
  rowId: string | number;
  openId: string | number | null;
  onOpenChange: (id: string | number | null) => void;
  items: SettingsActionItem[];
  label?: string;
  className?: string;
};

/**
 * Settings table row Actions menu — wraps RowActionsMenu with menuPortal on by default
 * so overflow-x-auto table cards never clip the dropdown.
 */
export function SettingsActionsMenu({
  rowId,
  openId,
  onOpenChange,
  items,
  label = "Actions",
  className = "",
}: SettingsActionsMenuProps) {
  return (
    <RowActionsMenu
      rowId={rowId}
      openId={openId}
      onOpenChange={onOpenChange}
      items={items}
      label={label}
      className={className}
      menuPortal
    />
  );
}

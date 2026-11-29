import { CHANNEL_LABEL } from '../lib/copy';
import type { Channel } from '../types';
import { Icon, type IconName } from './Icon';

export const CHANNEL_ICON: Record<Channel, IconName> = {
  email: 'mail',
  whatsapp: 'whatsapp',
  portal: 'phone',
  paper: 'paper',
};

export function ChannelBadge({ channel }: { channel: Channel }) {
  return (
    <span className={'channel channel--' + channel}>
      <span className="channel__icon"><Icon name={CHANNEL_ICON[channel]} size={20} /></span>
      <span className="channel__label">{CHANNEL_LABEL[channel]}</span>
    </span>
  );
}

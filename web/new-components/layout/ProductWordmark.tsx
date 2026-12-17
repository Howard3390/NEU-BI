import { APP_NAME } from '@/utils/constants/branding';
import Image from 'next/image';

export default function ProductWordmark() {
  return (
    <span className='inline-flex items-center gap-2 whitespace-nowrap'>
      <Image src='/LOGO_SMALL.png' alt='' width={26} height={26} className='shrink-0 object-contain' />
      <span className='text-sm font-semibold text-gray-900 dark:text-gray-100'>{APP_NAME}</span>
    </span>
  );
}

import { computed, ref } from 'vue'

/** Pagination di browser untuk daftar yang sudah dimuat utuh. */
export function usePaged<T>(items: () => T[], perPage: number) {
  const wanted = ref(1)
  // Dibatasi ke halaman terakhir, mis. setelah item terakhir di halaman itu dihapus.
  const page = computed(() => Math.min(wanted.value, Math.max(1, Math.ceil(items().length / perPage))))
  const shown = computed(() => items().slice((page.value - 1) * perPage, page.value * perPage))
  return { page, shown, perPage, go: (n: number) => { wanted.value = n } }
}

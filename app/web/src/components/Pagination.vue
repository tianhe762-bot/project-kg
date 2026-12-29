<script setup lang="ts">
import { NPagination } from 'naive-ui'

/** 分页：薄封装 Naive NPagination，统一 page/pageSize/total 契约。 */
const props = withDefaults(
  defineProps<{
    page: number
    pageSize?: number
    total: number
    pageSizes?: number[]
    showSizePicker?: boolean
    disabled?: boolean
  }>(),
  { pageSize: 20, pageSizes: () => [20, 50, 100], showSizePicker: true, disabled: false }
)

const emit = defineEmits<{
  (event: 'update:page', value: number): void
  (event: 'update:pageSize', value: number): void
}>()

function onUpdatePage(value: number): void {
  emit('update:page', value)
}

function onUpdatePageSize(value: number): void {
  emit('update:pageSize', value)
  emit('update:page', 1)
}
</script>

<template>
  <div v-if="total > 0" class="pagination">
    <NPagination
      :page="props.page"
      :page-size="props.pageSize"
      :item-count="props.total"
      :page-sizes="props.pageSizes"
      :show-size-picker="props.showSizePicker"
      :disabled="props.disabled"
      @update:page="onUpdatePage"
      @update:page-size="onUpdatePageSize"
    />
  </div>
</template>

<style scoped>
.pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
}
</style>

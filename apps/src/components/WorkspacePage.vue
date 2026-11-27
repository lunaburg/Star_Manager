<script setup>
defineProps({
  page: { type: [Object, Function], required: true },
  ctx: { type: Object, required: true }
});
</script>

<template>
  <!-- Cache one element-rooted instance per route, including async/fragment pages. -->
  <div class="workspace-page">
    <component :is="page" :ctx="ctx" />
  </div>
</template>

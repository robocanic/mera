<script setup lang="ts">
import { useId } from "vue";

import AppBrandMark, {
  type BrandMarkMood,
  type BrandMarkSize,
} from "./AppBrandMark.vue";

const props = withDefaults(
  defineProps<{
    size?: BrandMarkSize;
    mood?: BrandMarkMood;
    interactive?: boolean;
    headingTag?: "h1" | "span";
  }>(),
  {
    size: "sm",
    mood: "static",
    interactive: false,
    headingTag: "span",
  },
);

const uid = useId();
const leafLeftGradId = `${uid}-wm-ll`;
const leafRightGradId = `${uid}-wm-lr`;
const stemGradId = `${uid}-wm-stem`;
</script>

<template>
  <div
    class="brand-lockup"
    :class="[
      `brand-lockup--${props.size}`,
      { 'brand-lockup--interactive': props.interactive },
    ]"
    :data-mood="props.mood"
  >
    <AppBrandMark
      :size="props.size"
      :mood="props.mood"
      :interactive="props.interactive"
    />
    <component :is="props.headingTag" class="brand-lockup__heading">
      <svg
        class="brand-lockup__wordmark"
        xmlns="http://www.w3.org/2000/svg"
        viewBox="45 -70 1915 1075"
        fill="none"
        focusable="false"
        aria-hidden="true"
      >
        <defs>
          <linearGradient
            :id="leafLeftGradId"
            x1="18"
            y1="10"
            x2="32"
            y2="23"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0%" stop-color="#76E37A" />
            <stop offset="100%" stop-color="#29A64A" />
          </linearGradient>
          <linearGradient
            :id="leafRightGradId"
            x1="48"
            y1="6"
            x2="31"
            y2="23"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0%" stop-color="#7EE882" />
            <stop offset="100%" stop-color="#229942" />
          </linearGradient>
          <linearGradient
            :id="stemGradId"
            x1="32"
            y1="17"
            x2="32"
            y2="28"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0%" stop-color="#43C45E" />
            <stop offset="100%" stop-color="#1E8A3A" />
          </linearGradient>
        </defs>

        <path
          d="M724 548H427C444 530 461 511 476 491H886C931 491 956 473 956 441C956 409 931 392 886 392H556V340H778C823 340 848 323 848 293C848 263 823 247 778 247H556V198H836C881 198 906 180 906 149C906 118 881 100 836 100H556V65C556 43 535 30 497 30C459 30 437 55 437 100H163C118 100 93 118 93 149C93 180 118 198 163 198H437V247H224C179 247 154 264 154 293C154 323 179 340 224 340H437V392H115C70 392 45 410 45 441C45 473 70 491 115 491H324C279 542 213 592 127 634C110 642 101 653 95 665C81 694 96 726 130 737C146 741 164 739 184 729C213 713 240 698 266 681C301 724 340 762 384 795C308 822 224 842 137 855C119 858 106 866 97 876C76 901 80 935 110 955C124 963 141 966 163 962C284 942 399 911 502 866C599 913 713 943 846 962C886 967 912 952 933 917C935 915 936 913 937 911C958 878 940 857 887 850C792 839 706 821 630 797C692 756 745 708 788 649C815 611 811 581 786 566C757 549 739 545 724 548Z M374 645H641C604 683 558 716 505 744C453 716 409 683 374 645Z"
          fill="currentColor"
          fill-rule="evenodd"
        />
        <g transform="translate(970, 0)">
          <path
            d="M881 544H727V415H825C870 415 895 396 895 361C895 326 870 307 825 307H178C133 307 108 326 108 361C108 396 133 415 178 415H607V544H274C279 528 284 511 288 495C296 464 277 443 238 439C197 435 171 455 161 498C155 524 148 551 142 576C129 624 151 654 201 654H446C357 721 241 779 125 816C107 822 96 834 90 846C76 877 87 908 118 924C134 932 153 932 175 924C333 865 500 767 607 662V835C607 850 601 855 581 856C570 856 541 856 506 855C489 855 477 862 469 872C450 895 453 925 479 950C492 962 510 968 533 967C590 966 634 962 668 949C713 931 727 901 727 837V654H881C926 654 951 634 951 599C951 564 926 544 881 544Z"
            fill="currentColor"
            fill-rule="evenodd"
          />
          <rect x="64" y="128" width="308" height="76" rx="38" fill="currentColor" />
          <rect x="632" y="128" width="308" height="76" rx="38" fill="currentColor" />
          <g transform="translate(31.4, -142) scale(14.8)">
            <g class="brand-lockup__leaf-left">
              <path
                d="M31.4 22.2C24.2 22.4 18.6 18.4 17.6 11.6C17.4 10.4 18.4 9.5 19.6 9.8C26.4 11.2 30.8 15.6 31.4 22.2Z"
                :fill="`url(#${leafLeftGradId})`"
              />
              <path
                d="M21.2 12.6C24.8 14.8 28.2 17.8 31.2 21.8"
                stroke="#1E8238"
                stroke-opacity="0.55"
                stroke-width="1.35"
                stroke-linecap="round"
              />
            </g>
            <g class="brand-lockup__leaf-right">
              <path
                d="M32.4 21.8C32.2 13.6 37.8 6.8 47.8 5.2C49.2 5 50.2 6.2 49.8 7.5C47.4 16.2 41.2 21.4 32.4 21.8Z"
                :fill="`url(#${leafRightGradId})`"
              />
              <path
                d="M46.4 8.2C41.8 11.2 36.8 15.6 32.8 21.4"
                stroke="#1C7C34"
                stroke-opacity="0.55"
                stroke-width="1.5"
                stroke-linecap="round"
              />
            </g>
            <path
              d="M32 26.5C31.8 23.6 32 21.2 33.1 19"
              :stroke="`url(#${stemGradId})`"
              stroke-width="3.2"
              stroke-linecap="round"
            />
          </g>
        </g>
      </svg>
      <span class="visually-hidden">麦芽</span>
    </component>
  </div>
</template>

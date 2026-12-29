// Report the kernel lifetime high-water mark, not a sample or an RSS estimate.
#include <libproc.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
int main(int argc, char **argv) {
    struct rusage_info_v4 usage;
    if (argc != 2 || proc_pid_rusage(atoi(argv[1]), RUSAGE_INFO_V4, (rusage_info_t *)&usage))
        return 1;
    printf("%llu\n", (unsigned long long)usage.ri_lifetime_max_phys_footprint);
    return 0;
}

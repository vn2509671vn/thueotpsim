from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render


@login_required
def transactions_view(request):
    tx_qs = request.user.transactions.all()
    paginator = Paginator(tx_qs, 20)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)
    return render(
        request,
        "wallet/transactions.html",
        {
            "page_obj": page_obj,
        },
    )

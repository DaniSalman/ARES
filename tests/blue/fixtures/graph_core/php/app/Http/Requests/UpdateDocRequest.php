<?php

namespace App\Http\Requests;

use Illuminate\Foundation\Http\FormRequest;

class UpdateDocRequest extends FormRequest
{
    public function rules()
    {
        return ['body' => 'required'];
    }
}

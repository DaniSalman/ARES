import { Injectable } from '@nestjs/common';
import { InjectRepository } from '@nestjs/typeorm';
import { Repository } from 'typeorm';
import { Doc } from './doc.entity';
import { UpdateDocDto } from './dto';

@Injectable()
export class DocsService {
  constructor(@InjectRepository(Doc) private readonly docRepo: Repository<Doc>) {}

  findOne(id: string) {
    return this.docRepo.findOne({ where: { id } });
  }

  update(id: string, dto: UpdateDocDto) {
    return this.docRepo.update(id, dto);
  }
}
